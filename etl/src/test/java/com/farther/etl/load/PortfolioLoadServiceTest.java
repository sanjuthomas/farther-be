package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.dlq.FeedErrorCode;
import com.farther.etl.dlq.PoisonFeedException;
import com.farther.etl.entity.Account;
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
import com.farther.etl.versioning.LiveSecurity;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.Mockito;

class PortfolioLoadServiceTest {

    private static final Instant NOW = Instant.parse("2026-08-02T12:00:00Z");
    private static final Instant EVENT = Instant.parse("2025-03-02T14:30:00Z");
    private static final LocalDate AS_OF = LocalDate.of(2025, 3, 2);

    private final FeedParser feedParser = Mockito.mock(FeedParser.class);
    private final TotalValueValidator totalValueValidator = new TotalValueValidator();
    private final AdvisorRepository advisorRepository = Mockito.mock(AdvisorRepository.class);
    private final ClientRepository clientRepository = Mockito.mock(ClientRepository.class);
    private final AccountRepository accountRepository = Mockito.mock(AccountRepository.class);
    private final SecurityRepository securityRepository = Mockito.mock(SecurityRepository.class);
    private final HoldingRepository holdingRepository = Mockito.mock(HoldingRepository.class);
    private final FeedPayloadAppliedRepository feedPayloadAppliedRepository =
            Mockito.mock(FeedPayloadAppliedRepository.class);
    private final Clock clock = Clock.fixed(NOW, ZoneOffset.UTC);

    private PortfolioLoadService service;

    @BeforeEach
    void setUp() {
        service =
                new PortfolioLoadService(
                        feedParser,
                        totalValueValidator,
                        advisorRepository,
                        clientRepository,
                        accountRepository,
                        securityRepository,
                        holdingRepository,
                        feedPayloadAppliedRepository,
                        clock);
        when(advisorRepository.existsLive(anyString())).thenReturn(false);
        when(advisorRepository.insert(anyString(), anyInt(), any(), any())).thenReturn(true);
        when(clientRepository.findLive(anyString())).thenReturn(Optional.empty());
        when(accountRepository.findLatest(anyString())).thenReturn(Optional.empty());
        when(accountRepository.findLatestNonClosedByClientId(anyString(), any(LocalDate.class)))
                .thenReturn(List.of());
        when(accountRepository.findMaxVersionForDay(anyString(), any(LocalDate.class)))
                .thenReturn(Optional.empty());
        when(securityRepository.findLiveByCusipAndTicker(anyString(), anyString()))
                .thenReturn(Optional.empty());
        when(securityRepository.nextSecurityId()).thenReturn(41L, 42L, 43L, 44L);
        when(securityRepository.insert(
                        anyLong(), anyInt(), any(), any(), any(), any(), any(), any()))
                .thenReturn(true);
        when(holdingRepository.findMaxVersionForDay(anyString(), anyLong(), any(LocalDate.class)))
                .thenReturn(Optional.empty());
    }

    @Test
    void loadPortfolioInsertsFirstVersionsForAllEntities() {
        service.loadPortfolio(samplePortfolio());

        verify(advisorRepository).insert(eq("ADV-0001"), eq(1), eq(EVENT), eq(NOW));
        verify(clientRepository)
                .insert(
                        eq("CLT-10001"),
                        eq(1),
                        eq("Ada"),
                        eq("Lovelace"),
                        eq("ada@example.com"),
                        eq("ADV-0001"),
                        eq(EVENT),
                        eq(NOW));
        verify(securityRepository)
                .insert(
                        eq(41L),
                        eq(1),
                        eq("CASH"),
                        eq("CASHUSD001"),
                        eq("Cash or Cash Equivalent"),
                        eq("CASH"),
                        eq(EVENT),
                        eq(NOW));
        verify(securityRepository)
                .insert(
                        eq(42L),
                        eq(1),
                        eq("AAPL"),
                        eq("037833100"),
                        eq("Apple Inc"),
                        eq("US_EQUITY"),
                        eq(EVENT),
                        eq(NOW));
        verify(accountRepository)
                .insert(
                        eq("ACC-1"),
                        eq("CLT-10001"),
                        eq(1),
                        eq("INDIVIDUAL"),
                        eq("Apex"),
                        eq(LocalDate.of(2023, 3, 15)),
                        eq("ACTIVE"),
                        eq(AS_OF),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(41L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        eq(new BigDecimal("1000.00")),
                        eq(new BigDecimal("1000.00")),
                        eq(new BigDecimal("1000.00")),
                        eq(BigDecimal.ONE),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(42L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        eq(new BigDecimal("50")),
                        eq(new BigDecimal("10000.00")),
                        eq(new BigDecimal("11500.00")),
                        eq(new BigDecimal("230.00")),
                        eq(EVENT),
                        eq(NOW));
    }

    @Test
    void loadPortfolioSkipsAdvisorClientAndSecurityWhenUnchanged() {
        when(advisorRepository.existsLive("ADV-0001")).thenReturn(true);
        when(clientRepository.findLive("CLT-10001")).thenReturn(Optional.of(sampleLiveClient(3)));
        when(accountRepository.findLatest("ACC-1")).thenReturn(Optional.of(sampleLiveAccount()));
        when(accountRepository.findMaxVersionForDay("ACC-1", AS_OF)).thenReturn(Optional.of(4));
        when(securityRepository.findLiveByCusipAndTicker("CASHUSD001", "CASH"))
                .thenReturn(Optional.of(new LiveSecurity(9L)));
        when(securityRepository.findLiveByCusipAndTicker("037833100", "AAPL"))
                .thenReturn(Optional.of(new LiveSecurity(7L)));
        when(holdingRepository.findMaxVersionForDay("ACC-1", 9L, AS_OF)).thenReturn(Optional.of(1));
        when(holdingRepository.findMaxVersionForDay("ACC-1", 7L, AS_OF)).thenReturn(Optional.of(6));

        service.loadPortfolio(samplePortfolio());
        verify(advisorRepository, never()).insert(anyString(), anyInt(), any(), any());
        verify(clientRepository, never()).closeCurrent(anyString(), anyInt(), any());
        verify(clientRepository, never())
                .insert(anyString(), anyInt(), any(), any(), any(), any(), any(), any());
        verify(securityRepository, never())
                .insert(anyLong(), anyInt(), any(), any(), any(), any(), any(), any());
        verify(securityRepository, never()).nextSecurityId();
        verify(accountRepository)
                .insert(
                        eq("ACC-1"),
                        eq("CLT-10001"),
                        eq(5),
                        eq("INDIVIDUAL"),
                        eq("Apex"),
                        eq(LocalDate.of(2023, 3, 15)),
                        eq("ACTIVE"),
                        eq(AS_OF),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(9L),
                        eq(AS_OF),
                        eq(5),
                        eq(2),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(7L),
                        eq(AS_OF),
                        eq(5),
                        eq(7),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
    }

    @Test
    void loadPortfolioReusesPeerSecurityIdWhenInsertConflicts() {
        when(securityRepository.findLiveByCusipAndTicker("CASHUSD001", "CASH"))
                .thenReturn(Optional.empty(), Optional.of(new LiveSecurity(91L)));
        when(securityRepository.findLiveByCusipAndTicker("037833100", "AAPL"))
                .thenReturn(Optional.of(new LiveSecurity(7L)));
        when(securityRepository.nextSecurityId()).thenReturn(41L);
        when(securityRepository.insert(
                        eq(41L),
                        eq(1),
                        eq("CASH"),
                        eq("CASHUSD001"),
                        any(),
                        any(),
                        any(),
                        any()))
                .thenReturn(false);

        service.loadPortfolio(samplePortfolio());

        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(91L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(7L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
    }

    @Test
    void loadPortfolioVersionsClientWhenBusinessFieldsChange() {
        when(clientRepository.findLive("CLT-10001"))
                .thenReturn(
                        Optional.of(
                                new LiveClient(
                                        3, "Ada", "Lovelace", "old@example.com", "ADV-0001")));

        service.loadPortfolio(samplePortfolio());

        verify(clientRepository).closeCurrent("CLT-10001", 3, NOW);
        verify(clientRepository)
                .insert(
                        eq("CLT-10001"),
                        eq(4),
                        eq("Ada"),
                        eq("Lovelace"),
                        eq("ada@example.com"),
                        eq("ADV-0001"),
                        eq(EVENT),
                        eq(NOW));
    }

    @Test
    void loadPortfolioReusesExistingSecurityWithoutInsertOrClose() {
        when(securityRepository.findLiveByCusipAndTicker("CASHUSD001", "CASH"))
                .thenReturn(Optional.of(new LiveSecurity(9L)));
        when(securityRepository.findLiveByCusipAndTicker("037833100", "AAPL"))
                .thenReturn(Optional.of(new LiveSecurity(7L)));

        service.loadPortfolio(samplePortfolio());

        verify(securityRepository, never()).nextSecurityId();
        verify(securityRepository, never())
                .insert(anyLong(), anyInt(), any(), any(), any(), any(), any(), any());
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(9L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(7L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
    }

    @Test
    void reusesSecurityIdAcrossAccountsInSameFile() {
        ClientPortfolio portfolio = samplePortfolio();
        Account second = new Account();
        second.setAccountId("ACC-2");
        second.setAccountType("ROTH_IRA");
        second.setCustodian("Apex");
        second.setOpenedDate(LocalDate.of(2024, 1, 1));
        second.setStatus("ACTIVE");
        second.setTotalValue(new BigDecimal("12500.00"));
        second.setHoldings(List.of(cashHolding("1000.00"), aaplHolding()));
        portfolio.setAccounts(List.of(portfolio.getAccounts().getFirst(), second));

        service.loadPortfolio(portfolio);

        verify(securityRepository, Mockito.times(2)).nextSecurityId();
        verify(securityRepository)
                .insert(
                        eq(42L),
                        eq(1),
                        eq("AAPL"),
                        eq("037833100"),
                        anyString(),
                        anyString(),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-2"),
                        eq(42L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
    }

    @Test
    void loadFeedFileParsesPathThenLoads(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("CLT-10001.json");
        Files.writeString(file, "{}");
        FeedFileMessage message = new FeedFileMessage();
        message.setId(9L);
        message.setClientId("CLT-10001");
        message.setFileName("CLT-10001.json");
        message.setAbsolutePath(file.toString());
        when(feedParser.parseBytes(any(byte[].class), eq(file))).thenReturn(samplePortfolio());

        service.loadFeedFile(message);

        verify(feedPayloadAppliedRepository)
                .insert(
                        anyString(),
                        eq(9L),
                        eq("CLT-10001"),
                        eq("CLT-10001.json"),
                        eq(file.toString()));
        verify(feedParser).parseBytes(any(byte[].class), eq(file));
        verify(clientRepository)
                .insert(eq("CLT-10001"), eq(1), any(), any(), any(), any(), any(), any());
    }

    @Test
    void loadFeedFileRejectsMissingStagingFile(@TempDir Path dir) throws Exception {
        FeedFileMessage message = new FeedFileMessage();
        message.setAbsolutePath(dir.resolve("missing.json").toString());

        assertThatThrownBy(() -> service.loadFeedFile(message))
                .isInstanceOf(PoisonFeedException.class)
                .extracting(ex -> ((PoisonFeedException) ex).getErrorCode())
                .isEqualTo(FeedErrorCode.STAGING_FILE_MISSING);
        verify(feedParser, never()).parseBytes(any(), any());
        verify(feedPayloadAppliedRepository, never())
                .insert(anyString(), any(), any(), any(), any());
    }

    @Test
    void loadFeedFileRejectsClientIdMismatch(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("CLT-10001.json");
        Files.writeString(file, "{}");
        FeedFileMessage message = new FeedFileMessage();
        message.setClientId("CLT-OTHER");
        message.setAbsolutePath(file.toString());
        when(feedParser.parseBytes(any(byte[].class), eq(file))).thenReturn(samplePortfolio());

        assertThatThrownBy(() -> service.loadFeedFile(message))
                .isInstanceOf(PoisonFeedException.class)
                .extracting(ex -> ((PoisonFeedException) ex).getErrorCode())
                .isEqualTo(FeedErrorCode.CLIENT_ID_MISMATCH);
        verify(clientRepository, never())
                .insert(anyString(), anyInt(), any(), any(), any(), any(), any(), any());
    }

    @Test
    void loadFeedFileSkipsClientIdCheckWhenBlank(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("CLT-10001.json");
        Files.writeString(file, "{}");
        FeedFileMessage message = new FeedFileMessage();
        message.setClientId("   ");
        message.setAbsolutePath(file.toString());
        when(feedParser.parseBytes(any(byte[].class), eq(file))).thenReturn(samplePortfolio());

        service.loadFeedFile(message);

        verify(clientRepository)
                .insert(eq("CLT-10001"), eq(1), any(), any(), any(), any(), any(), any());
    }

    @Test
    void loadFeedFileThrowsDuplicatePayloadWhenChecksumExists(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("CLT-10001.json");
        Files.writeString(file, "{\"client_id\":\"CLT-10001\"}");
        FeedFileMessage message = new FeedFileMessage();
        message.setId(3L);
        message.setFileName("CLT-10001.json");
        message.setAbsolutePath(file.toString());
        Mockito.doThrow(new org.springframework.dao.DuplicateKeyException("dup"))
                .when(feedPayloadAppliedRepository)
                .insert(anyString(), any(), any(), any(), any());

        assertThatThrownBy(() -> service.loadFeedFile(message))
                .isInstanceOf(DuplicatePayloadException.class)
                .hasMessageContaining("Duplicate payload checksum=");

        verify(feedParser, never()).parseBytes(any(), any());
        verify(advisorRepository, never()).insert(anyString(), anyInt(), any(), any());
    }

    @Test
    void rejectsInvalidTotalValue() {
        ClientPortfolio portfolio = samplePortfolio();
        portfolio.getAccounts().getFirst().setTotalValue(new BigDecimal("99999.00"));

        assertThatThrownBy(() -> service.loadPortfolio(portfolio))
                .isInstanceOf(PoisonFeedException.class)
                .hasMessageContaining("total_value mismatch")
                .extracting(ex -> ((PoisonFeedException) ex).getErrorCode())
                .isEqualTo(FeedErrorCode.TOTAL_VALUE);
        verify(advisorRepository, never()).insert(anyString(), anyInt(), any(), any());
    }

    @Test
    void rejectsAccountImmutableFieldChange() {
        when(accountRepository.findLatest("ACC-1"))
                .thenReturn(
                        Optional.of(
                                new LiveAccount(
                                        "CLT-OTHER",
                                        "INDIVIDUAL",
                                        "Apex",
                                        LocalDate.of(2023, 3, 15))));

        assertThatThrownBy(() -> service.loadPortfolio(samplePortfolio()))
                .isInstanceOf(PoisonFeedException.class)
                .extracting(ex -> ((PoisonFeedException) ex).getErrorCode())
                .isEqualTo(FeedErrorCode.ACCOUNT_IMMUTABLE);
        verify(accountRepository, never())
                .insert(
                        anyString(),
                        any(),
                        anyInt(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any());
    }

    @Test
    void rejectsPartialAccountFeedOmittingOpenAccount() {
        when(accountRepository.findLatestNonClosedByClientId(eq("CLT-10001"), any(LocalDate.class)))
                .thenReturn(
                        List.of(new LiveClientAccount("ACC-1"), new LiveClientAccount("ACC-2")));

        assertThatThrownBy(() -> service.loadPortfolio(samplePortfolio()))
                .isInstanceOf(PoisonFeedException.class)
                .hasMessageContaining("ACC-2")
                .extracting(ex -> ((PoisonFeedException) ex).getErrorCode())
                .isEqualTo(FeedErrorCode.PARTIAL_ACCOUNT_FEED);
        verify(advisorRepository, never()).insert(anyString(), anyInt(), any(), any());
        verify(accountRepository, never())
                .insert(
                        anyString(),
                        any(),
                        anyInt(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any());
    }

    @Test
    void allowsOmittingClosedAccountFromFeed() {
        when(accountRepository.findLatestNonClosedByClientId(eq("CLT-10001"), any(LocalDate.class)))
                .thenReturn(List.of(new LiveClientAccount("ACC-1")));
        // CLOSED ACC-2 is not returned by findLatestNonClosedByClientId — omit is fine.
        when(securityRepository.findLiveByCusipAndTicker("CASHUSD001", "CASH"))
                .thenReturn(Optional.of(new LiveSecurity(9L)));
        when(securityRepository.findLiveByCusipAndTicker("037833100", "AAPL"))
                .thenReturn(Optional.of(new LiveSecurity(7L)));

        service.loadPortfolio(samplePortfolio());

        verify(accountRepository)
                .findLatestNonClosedByClientId("CLT-10001", LocalDate.of(2025, 3, 2));
        verify(accountRepository)
                .insert(
                        eq("ACC-1"),
                        eq("CLT-10001"),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any());
    }

    @Test
    void insertsOnlyFeedHoldingsWithoutClosingAbsentOnes() {
        when(securityRepository.findLiveByCusipAndTicker("CASHUSD001", "CASH"))
                .thenReturn(Optional.of(new LiveSecurity(9L)));
        when(securityRepository.findLiveByCusipAndTicker("037833100", "AAPL"))
                .thenReturn(Optional.of(new LiveSecurity(7L)));

        ClientPortfolio portfolio = samplePortfolio();
        portfolio.getAccounts().getFirst().setTotalValue(new BigDecimal("12500.00"));
        portfolio
                .getAccounts()
                .getFirst()
                .setHoldings(List.of(cashHolding("1000.00"), aaplHolding()));

        service.loadPortfolio(portfolio);

        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(9L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(7L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository, Mockito.times(2))
                .insert(
                        anyString(),
                        anyLong(),
                        any(LocalDate.class),
                        anyInt(),
                        anyInt(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any());
    }

    @Test
    void cashOnlyFeedInsertsCashHoldingOnly() {
        when(securityRepository.findLiveByCusipAndTicker("CASHUSD001", "CASH"))
                .thenReturn(Optional.of(new LiveSecurity(9L)));

        ClientPortfolio portfolio = samplePortfolio();
        portfolio.getAccounts().getFirst().setHoldings(List.of(cashHolding("12500.00")));
        portfolio.getAccounts().getFirst().setTotalValue(new BigDecimal("12500.00"));

        service.loadPortfolio(portfolio);

        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(9L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        eq(new BigDecimal("12500.00")),
                        eq(new BigDecimal("12500.00")),
                        eq(new BigDecimal("12500.00")),
                        eq(BigDecimal.ONE),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository, Mockito.times(1))
                .insert(
                        anyString(),
                        anyLong(),
                        any(LocalDate.class),
                        anyInt(),
                        anyInt(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any());
    }

    @Test
    void closedStatusInsertsAccountOnlyWithoutHoldings() {
        ClientPortfolio portfolio = samplePortfolio();
        Account account = portfolio.getAccounts().getFirst();
        account.setStatus("Closed");
        account.setHoldings(List.of());
        account.setTotalValue(new BigDecimal("0.00"));

        service.loadPortfolio(portfolio);

        verify(accountRepository)
                .insert(
                        eq("ACC-1"),
                        eq("CLT-10001"),
                        eq(1),
                        eq("INDIVIDUAL"),
                        eq("Apex"),
                        eq(LocalDate.of(2023, 3, 15)),
                        eq("CLOSED"),
                        eq(AS_OF),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository, never())
                .insert(
                        anyString(),
                        anyLong(),
                        any(LocalDate.class),
                        anyInt(),
                        anyInt(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any());
        verify(securityRepository, never())
                .insert(anyLong(), anyInt(), any(), any(), any(), any(), any(), any());
    }

    @Test
    void softStatusAliasKeepsHoldings() {
        ClientPortfolio portfolio = samplePortfolio();
        portfolio.getAccounts().getFirst().setStatus("Under Review");

        service.loadPortfolio(portfolio);

        verify(accountRepository)
                .insert(
                        eq("ACC-1"),
                        anyString(),
                        eq(1),
                        anyString(),
                        anyString(),
                        any(),
                        eq("PENDING"),
                        any(),
                        any(),
                        any());
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(42L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
    }

    @Test
    void rejectsClosedAccountWithHoldings() {
        ClientPortfolio portfolio = samplePortfolio();
        portfolio.getAccounts().getFirst().setStatus("CLOSED");

        assertThatThrownBy(() -> service.loadPortfolio(portfolio))
                .isInstanceOf(PoisonFeedException.class)
                .extracting(ex -> ((PoisonFeedException) ex).getErrorCode())
                .isEqualTo(FeedErrorCode.CLOSED_WITH_HOLDINGS);
        verify(advisorRepository, never()).insert(anyString(), anyInt(), any(), any());
    }

    @Test
    void rejectsUnknownAccountStatus() {
        ClientPortfolio portfolio = samplePortfolio();
        portfolio.getAccounts().getFirst().setStatus("FROZEN");

        assertThatThrownBy(() -> service.loadPortfolio(portfolio))
                .isInstanceOf(PoisonFeedException.class)
                .extracting(ex -> ((PoisonFeedException) ex).getErrorCode())
                .isEqualTo(FeedErrorCode.UNKNOWN_STATUS);
        verify(advisorRepository, never()).insert(anyString(), anyInt(), any(), any());
    }

    @Test
    void reAddAfterSellUsesMaxVersionForDayPlusOne() {
        when(securityRepository.findLiveByCusipAndTicker("CASHUSD001", "CASH"))
                .thenReturn(Optional.of(new LiveSecurity(9L)));
        when(securityRepository.findLiveByCusipAndTicker("037833100", "AAPL"))
                .thenReturn(Optional.of(new LiveSecurity(7L)));
        when(holdingRepository.findMaxVersionForDay("ACC-1", 7L, AS_OF)).thenReturn(Optional.of(2));
        when(holdingRepository.findMaxVersionForDay("ACC-1", 9L, AS_OF))
                .thenReturn(Optional.empty());

        service.loadPortfolio(samplePortfolio());

        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(7L),
                        eq(AS_OF),
                        eq(1),
                        eq(3),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(9L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
    }

    @Test
    void duplicateCusipAndTickerInSameAccountLastWins() {
        when(securityRepository.findLiveByCusipAndTicker("CASHUSD001", "CASH"))
                .thenReturn(Optional.of(new LiveSecurity(9L)));
        when(securityRepository.findLiveByCusipAndTicker("037833100", "AAPL"))
                .thenReturn(Optional.of(new LiveSecurity(7L)));

        Holding first = aaplHolding();
        first.setQuantity(new BigDecimal("10"));
        first.setMarketValue(new BigDecimal("2300.00"));
        first.setCostBasis(new BigDecimal("2000.00"));
        Holding second = aaplHolding();
        second.setQuantity(new BigDecimal("25"));
        second.setMarketValue(new BigDecimal("5750.00"));
        second.setCostBasis(new BigDecimal("5000.00"));

        ClientPortfolio portfolio = samplePortfolio();
        Account account = portfolio.getAccounts().getFirst();
        account.setHoldings(List.of(cashHolding("1000.00"), first, second));
        account.setTotalValue(new BigDecimal("9050.00"));

        service.loadPortfolio(portfolio);

        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(7L),
                        eq(AS_OF),
                        eq(1),
                        eq(1),
                        eq(new BigDecimal("25")),
                        eq(new BigDecimal("5000.00")),
                        eq(new BigDecimal("5750.00")),
                        eq(new BigDecimal("230.00")),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository, Mockito.times(2))
                .insert(
                        anyString(),
                        anyLong(),
                        any(LocalDate.class),
                        anyInt(),
                        anyInt(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any());
    }

    private static LiveClient sampleLiveClient(int version) {
        return new LiveClient(version, "Ada", "Lovelace", "ada@example.com", "ADV-0001");
    }

    private static LiveAccount sampleLiveAccount() {
        return new LiveAccount("CLT-10001", "INDIVIDUAL", "Apex", LocalDate.of(2023, 3, 15));
    }

    private static ClientPortfolio samplePortfolio() {
        Client client = new Client();
        client.setClientId("CLT-10001");
        client.setFirstName("Ada");
        client.setLastName("Lovelace");
        client.setEmail("ada@example.com");
        client.setAdvisorId("ADV-0001");

        Advisor advisor = new Advisor();
        advisor.setAdvisorId("ADV-0001");

        Account account = new Account();
        account.setAccountId("ACC-1");
        account.setAccountType("INDIVIDUAL");
        account.setCustodian("Apex");
        account.setOpenedDate(LocalDate.of(2023, 3, 15));
        account.setStatus("ACTIVE");
        account.setTotalValue(new BigDecimal("12500.00"));
        account.setHoldings(List.of(cashHolding("1000.00"), aaplHolding()));

        ClientPortfolio portfolio = new ClientPortfolio();
        portfolio.setClient(client);
        portfolio.setAdvisor(advisor);
        portfolio.setLastUpdated(EVENT);
        portfolio.setAccounts(List.of(account));
        return portfolio;
    }

    private static Holding cashHolding(String amount) {
        Security security = new Security();
        security.setTicker("CASH");
        security.setCusip("CASHUSD001");
        security.setDescription("Cash or Cash Equivalent");
        security.setAssetClass("CASH");

        Holding holding = new Holding();
        holding.setSecurity(security);
        holding.setQuantity(new BigDecimal(amount));
        holding.setMarketValue(new BigDecimal(amount));
        holding.setCostBasis(new BigDecimal(amount));
        holding.setPrice(BigDecimal.ONE);
        return holding;
    }

    private static Holding aaplHolding() {
        Security security = new Security();
        security.setTicker("AAPL");
        security.setCusip("037833100");
        security.setDescription("Apple Inc");
        security.setAssetClass("US_EQUITY");

        Holding holding = new Holding();
        holding.setSecurity(security);
        holding.setQuantity(new BigDecimal("50"));
        holding.setMarketValue(new BigDecimal("11500.00"));
        holding.setCostBasis(new BigDecimal("10000.00"));
        holding.setPrice(new BigDecimal("230.00"));
        return holding;
    }
}
