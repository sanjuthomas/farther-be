package com.farther.etl.load;

import com.farther.etl.dlq.FeedErrorCode;
import com.farther.etl.dlq.PoisonFeedException;
import com.farther.etl.entity.Account;
import com.farther.etl.entity.AccountStatus;
import com.farther.etl.entity.Advisor;
import com.farther.etl.entity.Client;
import com.farther.etl.entity.ClientPortfolio;
import com.farther.etl.entity.Holding;
import com.farther.etl.entity.Security;
import com.farther.etl.feed.FeedParser;
import com.farther.etl.feed.TotalValueValidator;
import com.farther.etl.kafka.FeedFileMessage;
import com.farther.etl.versioning.CurrentSecurity;
import com.farther.etl.versioning.CurrentVersion;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Slf4j
@Service
@RequiredArgsConstructor
public class PortfolioLoadService {

    private final FeedParser feedParser;
    private final TotalValueValidator totalValueValidator;
    private final AdvisorRepository advisorRepository;
    private final ClientRepository clientRepository;
    private final AccountRepository accountRepository;
    private final SecurityRepository securityRepository;
    private final HoldingRepository holdingRepository;
    private final Clock clock;

    @Transactional
    public void loadFeedFile(FeedFileMessage message) throws Exception {
        Path path = Path.of(message.getAbsolutePath());
        if (!Files.isRegularFile(path)) {
            throw new PoisonFeedException(
                    FeedErrorCode.STAGING_FILE_MISSING,
                    "Staging file missing or not a regular file: " + path,
                    new NoSuchFileException(path.toString()));
        }
        ClientPortfolio portfolio = feedParser.parseFile(path);
        if (message.getClientId() != null
                && !message.getClientId().isBlank()
                && !message.getClientId().equals(portfolio.getClient().getClientId())) {
            throw new PoisonFeedException(
                    FeedErrorCode.CLIENT_ID_MISMATCH,
                    "Kafka client_id="
                            + message.getClientId()
                            + " does not match JSON client_id="
                            + portfolio.getClient().getClientId());
        }
        loadPortfolio(portfolio);
        log.info(
                "Loaded portfolio file clientId={} path={} accounts={}",
                portfolio.getClient().getClientId(),
                path,
                portfolio.getAccounts().size());
    }

    @Transactional
    public void loadPortfolio(ClientPortfolio portfolio) {
        Instant now = clock.instant();
        Instant eventTs = portfolio.getLastUpdated();
        LocalDate asOfDate = eventTs.atZone(ZoneOffset.UTC).toLocalDate();
        Client client = portfolio.getClient();

        for (Account account : portfolio.getAccounts()) {
            AccountStatus status;
            try {
                status = AccountStatus.fromFeed(account.getStatus());
            } catch (IllegalArgumentException ex) {
                throw new PoisonFeedException(FeedErrorCode.UNKNOWN_STATUS, ex.getMessage(), ex);
            }
            account.setStatus(status.name());
            List<Holding> holdings =
                    account.getHoldings() == null ? List.of() : account.getHoldings();
            if (status.isClosed() && !holdings.isEmpty()) {
                throw new PoisonFeedException(
                        FeedErrorCode.CLOSED_WITH_HOLDINGS,
                        "CLOSED account "
                                + account.getAccountId()
                                + " must have empty holdings, got "
                                + holdings.size());
            }
            try {
                totalValueValidator.validate(account);
            } catch (IllegalArgumentException ex) {
                FeedErrorCode code = ex.getMessage() != null && ex.getMessage().contains("total_value")
                        ? FeedErrorCode.TOTAL_VALUE
                        : FeedErrorCode.MISSING_FIELD;
                throw new PoisonFeedException(code, ex.getMessage(), ex);
            }
        }

        upsertAdvisor(portfolio.getAdvisor(), eventTs, now);
        upsertClient(client, eventTs, now);

        Map<String, Long> securityIdByCusip = new HashMap<>();
        for (Account account : portfolio.getAccounts()) {
            for (Holding holding : account.getHoldings()) {
                Security security = holding.getSecurity();
                securityIdByCusip.computeIfAbsent(
                        security.getCusip(), cusip -> upsertSecurity(security, eventTs, now));
                security.setSecurityId(securityIdByCusip.get(security.getCusip()));
            }
        }

        for (Account account : portfolio.getAccounts()) {
            AccountStatus status = AccountStatus.valueOf(account.getStatus());
            upsertAccount(account, client.getClientId(), asOfDate, eventTs, now);
            if (status.isClosed()) {
                closeAbsentHoldings(account.getAccountId(), Set.of(), now);
                continue;
            }
            Set<Long> presentSecurityIds = new HashSet<>();
            List<Holding> holdings =
                    account.getHoldings() == null ? List.of() : account.getHoldings();
            for (Holding holding : holdings) {
                upsertHolding(account.getAccountId(), holding, eventTs, now);
                presentSecurityIds.add(holding.getSecurity().getSecurityId());
            }
            closeAbsentHoldings(account.getAccountId(), presentSecurityIds, now);
        }
    }

    /**
     * Feed holdings are a full account snapshot: close any current position not present in this
     * load (full sell-off or dropped from opening balance). No replacement row is inserted.
     */
    private void closeAbsentHoldings(String accountId, Set<Long> presentSecurityIds, Instant now) {
        for (var current : holdingRepository.findCurrentByAccount(accountId)) {
            if (!presentSecurityIds.contains(current.getSecurityId())) {
                holdingRepository.closeCurrent(
                        accountId, current.getSecurityId(), current.getVersionNumber(), now);
            }
        }
    }

    private void upsertAdvisor(Advisor advisor, Instant eventTs, Instant now) {
        String advisorId = advisor.getAdvisorId();
        var current = advisorRepository.findCurrent(advisorId);
        int nextVersion = current.map(c -> c.getVersionNumber() + 1).orElse(1);
        current.ifPresent(c -> advisorRepository.closeCurrent(advisorId, c.getVersionNumber(), now));
        advisorRepository.insert(advisorId, nextVersion, eventTs, now);
    }

    private void upsertClient(Client client, Instant eventTs, Instant now) {
        var current = clientRepository.findCurrent(client.getClientId());
        int nextVersion = current.map(c -> c.getVersionNumber() + 1).orElse(1);
        current.ifPresent(
                c -> clientRepository.closeCurrent(client.getClientId(), c.getVersionNumber(), now));
        clientRepository.insert(
                client.getClientId(),
                nextVersion,
                client.getFirstName(),
                client.getLastName(),
                client.getEmail(),
                client.getAdvisorId(),
                eventTs,
                now);
    }

    private long upsertSecurity(Security security, Instant eventTs, Instant now) {
        var current = securityRepository.findCurrentByCusip(security.getCusip());
        long securityId = current.map(CurrentSecurity::getSecurityId).orElseGet(securityRepository::nextSecurityId);
        int nextVersion = current.map(c -> c.getVersionNumber() + 1).orElse(1);
        current.ifPresent(
                c -> securityRepository.closeCurrent(c.getSecurityId(), c.getVersionNumber(), now));
        securityRepository.insert(
                securityId,
                nextVersion,
                security.getTicker(),
                security.getCusip(),
                security.getDescription(),
                security.getAssetClass(),
                eventTs,
                now);
        security.setSecurityId(securityId);
        return securityId;
    }

    private void upsertAccount(
            Account account,
            String clientId,
            LocalDate asOfDate,
            Instant eventTs,
            Instant now) {
        var current = accountRepository.findCurrent(account.getAccountId());
        int nextVersion = current.map(CurrentVersion::getVersionNumber).map(v -> v + 1).orElse(1);
        current.ifPresent(
                c -> accountRepository.closeCurrent(account.getAccountId(), c.getVersionNumber(), now));
        accountRepository.insert(
                account.getAccountId(),
                clientId,
                nextVersion,
                account.getAccountType(),
                account.getCustodian(),
                account.getOpenedDate(),
                account.getStatus(),
                account.getCashBalance(),
                account.getTotalValue(),
                asOfDate,
                eventTs,
                now);
    }

    private void upsertHolding(String accountId, Holding holding, Instant eventTs, Instant now) {
        long securityId = holding.getSecurity().getSecurityId();
        var current = holdingRepository.findCurrent(accountId, securityId);
        // Prefer current+1 when open; otherwise max+1 so a sold-then-rebought position does not
        // collide with a prior closed version_number.
        int nextVersion = current.map(c -> c.getVersionNumber() + 1)
                .orElseGet(
                        () -> holdingRepository.findMaxVersion(accountId, securityId).orElse(0) + 1);
        current.ifPresent(
                c -> holdingRepository.closeCurrent(accountId, securityId, c.getVersionNumber(), now));
        holdingRepository.insert(
                accountId,
                securityId,
                nextVersion,
                holding.getQuantity(),
                holding.getCostBasis(),
                holding.getMarketValue(),
                holding.getPrice(),
                eventTs,
                now);
    }
}
