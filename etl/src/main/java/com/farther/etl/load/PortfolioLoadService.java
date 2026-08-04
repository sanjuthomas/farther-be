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
import com.farther.etl.feed.FeedFileMessage;
import com.farther.etl.feed.FeedParser;
import com.farther.etl.feed.TotalValueValidator;
import com.farther.etl.versioning.LiveAccount;
import com.farther.etl.versioning.LiveClient;
import com.farther.etl.versioning.LiveClientAccount;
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
    private final FeedPayloadAppliedRepository feedPayloadAppliedRepository;
    private final Clock clock;

    /**
     * Reads staging bytes, records payload SHA-256, and loads the portfolio.
     *
     * @return SHA-256 hex of the staged client JSON (for {@code ops.feed_file.payload_checksum})
     */
    @Transactional
    public String loadFeedFile(FeedFileMessage message) throws Exception {
        Path path = Path.of(message.getAbsolutePath());
        if (!Files.isRegularFile(path)) {
            throw new PoisonFeedException(
                    FeedErrorCode.STAGING_FILE_MISSING,
                    "Staging file missing or not a regular file: " + path,
                    new NoSuchFileException(path.toString()));
        }
        byte[] payloadBytes = Files.readAllBytes(path);
        String checksum = PayloadChecksum.sha256Hex(payloadBytes);
        try {
            feedPayloadAppliedRepository.insert(
                    checksum,
                    message.getId(),
                    message.getClientId(),
                    message.getFileName(),
                    message.getAbsolutePath());
        } catch (org.springframework.dao.DuplicateKeyException ex) {
            throw new DuplicatePayloadException(checksum, message.getFileName(), ex);
        } catch (org.springframework.dao.DataIntegrityViolationException ex) {
            if (com.farther.etl.dlq.FeedFailureClassifier.isUniqueViolation(ex)) {
                throw new DuplicatePayloadException(checksum, message.getFileName(), ex);
            }
            throw ex;
        }

        ClientPortfolio portfolio = feedParser.parseBytes(payloadBytes, path);
        if (message.getClientId() != null
                && !message.getClientId().isBlank()
                && !message.getClientId().equals(portfolio.getClient().getClientId())) {
            throw new PoisonFeedException(
                    FeedErrorCode.CLIENT_ID_MISMATCH,
                    "Outbox client_id="
                            + message.getClientId()
                            + " does not match JSON client_id="
                            + portfolio.getClient().getClientId());
        }
        loadPortfolio(portfolio);
        log.info(
                "Loaded portfolio file clientId={} path={} accounts={} checksum={}",
                portfolio.getClient().getClientId(),
                path,
                portfolio.getAccounts().size(),
                checksum);
        return checksum;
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

        // All-or-nothing: every non-CLOSED account known as of this feed day must appear.
        assertFullAccountCoverage(client.getClientId(), portfolio.getAccounts(), asOfDate);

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
            int accountVersion =
                    insertAccountVersion(account, client.getClientId(), asOfDate, eventTs, now);
            if (status.isClosed()) {
                continue;
            }
            List<Holding> holdings =
                    account.getHoldings() == null ? List.of() : account.getHoldings();
            for (Holding holding : holdings) {
                insertHoldingVersion(
                        account.getAccountId(), accountVersion, holding, asOfDate, eventTs, now);
            }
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
     * Client feeds are a full snapshot of open accounts for the feed's as-of day. Omitting any
     * account that was non-CLOSED on or before {@code asOfDate} (latest version with {@code
     * as_of_date <= asOfDate}) is poison — without comparing against newer days' books.
     */
    private void assertFullAccountCoverage(
            String clientId, List<Account> feedAccounts, LocalDate asOfDate) {
        Set<String> feedAccountIds = new HashSet<>();
        for (Account account : feedAccounts) {
            feedAccountIds.add(account.getAccountId());
        }
        List<String> omitted =
                accountRepository.findLatestNonClosedByClientId(clientId, asOfDate).stream()
                        .map(LiveClientAccount::getAccountId)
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
                            + "; every non-CLOSED account as of "
                            + asOfDate
                            + " must appear in the feed");
        }
    }

    /**
     * Insert if missing; never version (advisor has no mutable attributes). Concurrent first-seen
     * inserts use {@code ON CONFLICT DO NOTHING} so peer workers converge without unique-violation
     * transients.
     */
    private void upsertAdvisor(Advisor advisor, Instant eventTs, Instant now) {
        String advisorId = advisor.getAdvisorId();
        if (advisorRepository.existsLive(advisorId)) {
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
     * not change via the portfolio feed in this demo. Unknown pair → new security_id. Concurrent
     * first-seen inserts use {@code ON CONFLICT DO NOTHING} then re-read the live row so peer
     * workers share one security_id.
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
        boolean inserted =
                securityRepository.insert(
                        securityId,
                        1,
                        security.getTicker(),
                        security.getCusip(),
                        security.getDescription(),
                        security.getAssetClass(),
                        eventTs,
                        now);
        if (inserted) {
            security.setSecurityId(securityId);
            return securityId;
        }
        long peerId =
                securityRepository
                        .findLiveByCusipAndTicker(security.getCusip(), security.getTicker())
                        .orElseThrow(
                                () ->
                                        new IllegalStateException(
                                                "security insert conflict but no live row for cusip="
                                                        + security.getCusip()
                                                        + " ticker="
                                                        + security.getTicker()))
                        .getSecurityId();
        security.setSecurityId(peerId);
        return peerId;
    }

    /**
     * Always append a new account version for this as_of_date (corrections bump version_number).
     * Immutable fields must match the latest prior version or DLQ.
     *
     * @return the new account {@code version_number} for this day (for holding correlation)
     */
    private int insertAccountVersion(
            Account account, String clientId, LocalDate asOfDate, Instant eventTs, Instant now) {
        var latest = accountRepository.findLatest(account.getAccountId());
        if (latest.isPresent()) {
            assertAccountImmutables(latest.get(), account, clientId);
        }
        int nextVersion =
                accountRepository.findMaxVersionForDay(account.getAccountId(), asOfDate).orElse(0)
                        + 1;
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
        return nextVersion;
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

    /** Always append a new holding version for this as_of_date when present in the feed. */
    private void insertHoldingVersion(
            String accountId,
            int accountVersionNumber,
            Holding holding,
            LocalDate asOfDate,
            Instant eventTs,
            Instant now) {
        long securityId = holding.getSecurity().getSecurityId();
        int nextVersion =
                holdingRepository.findMaxVersionForDay(accountId, securityId, asOfDate).orElse(0)
                        + 1;
        holdingRepository.insert(
                accountId,
                securityId,
                asOfDate,
                accountVersionNumber,
                nextVersion,
                holding.getQuantity(),
                holding.getCostBasis(),
                holding.getMarketValue(),
                holding.getPrice(),
                eventTs,
                now);
    }
}
