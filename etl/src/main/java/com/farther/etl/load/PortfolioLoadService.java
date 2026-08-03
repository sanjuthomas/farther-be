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
import com.farther.etl.versioning.LiveAccount;
import com.farther.etl.versioning.LiveClient;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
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
                FeedErrorCode code =
                        ex.getMessage() != null && ex.getMessage().contains("total_value")
                                ? FeedErrorCode.TOTAL_VALUE
                                : FeedErrorCode.MISSING_FIELD;
                throw new PoisonFeedException(code, ex.getMessage(), ex);
            }
            // Collapse duplicate (cusip, ticker) to last-wins after total_value validation.
            account.setHoldings(lastWinsByCusipAndTicker(holdings));
        }

        // All-or-nothing: every live non-CLOSED account for this client must appear.
        assertFullAccountCoverage(client.getClientId(), portfolio.getAccounts());

        upsertAdvisor(portfolio.getAdvisor(), eventTs, now);
        upsertClient(client, eventTs, now);

        Map<String, Long> securityIdByKey = new HashMap<>();
        for (Account account : portfolio.getAccounts()) {
            for (Holding holding : account.getHoldings()) {
                Security security = holding.getSecurity();
                String key = securityKey(security.getCusip(), security.getTicker());
                securityIdByKey.computeIfAbsent(
                        key, ignored -> resolveSecurity(security, eventTs, now));
                security.setSecurityId(securityIdByKey.get(key));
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
     * Keep the last holding for each (cusip, ticker) in feed order. Used after total_value
     * validation so the checksum still includes every line.
     */
    static List<Holding> lastWinsByCusipAndTicker(List<Holding> holdings) {
        if (holdings == null || holdings.isEmpty()) {
            return List.of();
        }
        Map<String, Holding> byKey = new LinkedHashMap<>();
        for (Holding holding : holdings) {
            Security security = holding.getSecurity();
            byKey.put(securityKey(security.getCusip(), security.getTicker()), holding);
        }
        return new ArrayList<>(byKey.values());
    }

    private static String securityKey(String cusip, String ticker) {
        return cusip + '\0' + ticker;
    }

    /**
     * Client feeds are a full snapshot of open accounts. Omitting any live non-CLOSED account is
     * poison (DLQ) — all-or-nothing with the rest of the pipeline.
     */
    private void assertFullAccountCoverage(String clientId, List<Account> feedAccounts) {
        Set<String> feedAccountIds = new HashSet<>();
        for (Account account : feedAccounts) {
            feedAccountIds.add(account.getAccountId());
        }
        List<String> omitted =
                accountRepository.findLiveNonClosedByClientId(clientId).stream()
                        .map(a -> a.getAccountId())
                        .filter(id -> !feedAccountIds.contains(id))
                        .sorted()
                        .toList();
        if (!omitted.isEmpty()) {
            throw new PoisonFeedException(
                    FeedErrorCode.PARTIAL_ACCOUNT_FEED,
                    "Client "
                            + clientId
                            + " feed omits open account(s) "
                            + omitted
                            + "; every non-CLOSED current account must appear in the feed");
        }
    }

    private void closeAbsentHoldings(String accountId, Set<Long> presentSecurityIds, Instant now) {
        for (var current : holdingRepository.findLiveByAccount(accountId)) {
            if (!presentSecurityIds.contains(current.getSecurityId())) {
                holdingRepository.closeCurrent(
                        accountId, current.getSecurityId(), current.getVersionNumber(), now);
            }
        }
    }

    /** Insert if missing; never version (advisor has no mutable attributes). */
    private void upsertAdvisor(Advisor advisor, Instant eventTs, Instant now) {
        String advisorId = advisor.getAdvisorId();
        if (advisorRepository.findLive(advisorId).isPresent()) {
            return;
        }
        advisorRepository.insert(advisorId, 1, eventTs, now);
    }

    /** Insert if missing; version only when first/last/email/advisor_id change. */
    private void upsertClient(Client client, Instant eventTs, Instant now) {
        var current = clientRepository.findLive(client.getClientId());
        if (current.isPresent() && sameClientBusiness(current.get(), client)) {
            return;
        }
        int nextVersion = current.map(c -> c.getVersionNumber() + 1).orElse(1);
        current.ifPresent(
                c ->
                        clientRepository.closeCurrent(
                                client.getClientId(), c.getVersionNumber(), now));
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

    private static boolean sameClientBusiness(LiveClient current, Client feed) {
        return Objects.equals(current.getFirstName(), feed.getFirstName())
                && Objects.equals(current.getLastName(), feed.getLastName())
                && Objects.equals(current.getEmail(), feed.getEmail())
                && Objects.equals(current.getAdvisorId(), feed.getAdvisorId());
    }

    /**
     * Resolve security by (cusip, ticker). Never versions an existing row — identity attributes do
     * not change via the portfolio feed in this demo. Unknown pair → new security_id.
     */
    private long resolveSecurity(Security security, Instant eventTs, Instant now) {
        var current =
                securityRepository.findLiveByCusipAndTicker(
                        security.getCusip(), security.getTicker());
        if (current.isPresent()) {
            long securityId = current.get().getSecurityId();
            security.setSecurityId(securityId);
            return securityId;
        }
        long securityId = securityRepository.nextSecurityId();
        securityRepository.insert(
                securityId,
                1,
                security.getTicker(),
                security.getCusip(),
                security.getDescription(),
                security.getAssetClass(),
                eventTs,
                now);
        security.setSecurityId(securityId);
        return securityId;
    }

    /**
     * Always insert a new account version each feed (as_of_date / PIT for the view). Immutable
     * fields (client_id, account_type, custodian, opened_date) must match current or DLQ; status
     * and as_of_date may differ.
     */
    private void upsertAccount(
            Account account, String clientId, LocalDate asOfDate, Instant eventTs, Instant now) {
        var current = accountRepository.findLive(account.getAccountId());
        if (current.isPresent()) {
            assertAccountImmutables(current.get(), account, clientId);
        }
        int nextVersion = current.map(LiveAccount::getVersionNumber).map(v -> v + 1).orElse(1);
        current.ifPresent(
                c ->
                        accountRepository.closeCurrent(
                                account.getAccountId(), c.getVersionNumber(), now));
        accountRepository.insert(
                account.getAccountId(),
                clientId,
                nextVersion,
                account.getAccountType(),
                account.getCustodian(),
                account.getOpenedDate(),
                account.getStatus(),
                asOfDate,
                eventTs,
                now);
    }

    private static void assertAccountImmutables(
            LiveAccount current, Account feed, String clientId) {
        if (!Objects.equals(current.getClientId(), clientId)
                || !Objects.equals(current.getAccountType(), feed.getAccountType())
                || !Objects.equals(current.getCustodian(), feed.getCustodian())
                || !Objects.equals(current.getOpenedDate(), feed.getOpenedDate())) {
            throw new PoisonFeedException(
                    FeedErrorCode.ACCOUNT_IMMUTABLE,
                    "Immutable account fields changed for account "
                            + feed.getAccountId()
                            + ": client_id/account_type/custodian/opened_date must match current");
        }
    }

    /** Always close+insert a new holding version when present in the feed. */
    private void upsertHolding(String accountId, Holding holding, Instant eventTs, Instant now) {
        long securityId = holding.getSecurity().getSecurityId();
        var current = holdingRepository.findLive(accountId, securityId);
        int nextVersion =
                current.map(c -> c.getVersionNumber() + 1)
                        .orElseGet(
                                () ->
                                        holdingRepository
                                                        .findMaxVersion(accountId, securityId)
                                                        .orElse(0)
                                                + 1);
        current.ifPresent(
                c ->
                        holdingRepository.closeCurrent(
                                accountId, securityId, c.getVersionNumber(), now));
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
