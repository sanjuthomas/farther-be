package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;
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
import com.farther.etl.feed.FeedParser;
import com.farther.etl.feed.TotalValueValidator;
import com.farther.etl.kafka.FeedFileMessage;
import com.farther.etl.versioning.CurrentHolding;
import com.farther.etl.versioning.CurrentSecurity;
import com.farther.etl.versioning.CurrentVersion;
import java.lang.reflect.Method;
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

    private final FeedParser feedParser = Mockito.mock(FeedParser.class);
    private final TotalValueValidator totalValueValidator = new TotalValueValidator();
    private final AdvisorRepository advisorRepository = Mockito.mock(AdvisorRepository.class);
    private final ClientRepository clientRepository = Mockito.mock(ClientRepository.class);
    private final AccountRepository accountRepository = Mockito.mock(AccountRepository.class);
    private final SecurityRepository securityRepository = Mockito.mock(SecurityRepository.class);
    private final HoldingRepository holdingRepository = Mockito.mock(HoldingRepository.class);
    private final Clock clock = Clock.fixed(NOW, ZoneOffset.UTC);

    private PortfolioLoadService service;

    @BeforeEach
    void setUp() {
        service = new PortfolioLoadService(
                feedParser,
                totalValueValidator,
                advisorRepository,
                clientRepository,
                accountRepository,
                securityRepository,
                holdingRepository,
                clock);
        when(advisorRepository.findCurrent(anyString())).thenReturn(Optional.empty());
        when(clientRepository.findCurrent(anyString())).thenReturn(Optional.empty());
        when(accountRepository.findCurrent(anyString())).thenReturn(Optional.empty());
        when(securityRepository.findCurrentByCusip(anyString())).thenReturn(Optional.empty());
        when(securityRepository.nextSecurityId()).thenReturn(42L);
        when(holdingRepository.findCurrent(anyString(), anyLong())).thenReturn(Optional.empty());
        when(holdingRepository.findCurrentByAccount(anyString())).thenReturn(List.of());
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
                        eq(new BigDecimal("1000.00")),
                        eq(new BigDecimal("12500.00")),
                        eq(LocalDate.of(2025, 3, 2)),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(42L),
                        eq(1),
                        eq(new BigDecimal("50")),
                        eq(new BigDecimal("10000.00")),
                        eq(new BigDecimal("11500.00")),
                        eq(new BigDecimal("230.00")),
                        eq(EVENT),
                        eq(NOW));
        verify(advisorRepository, never()).closeCurrent(anyString(), anyInt(), any());
    }

    @Test
    void loadPortfolioClosesExistingVersionsAndInsertsNext() {
        when(advisorRepository.findCurrent("ADV-0001")).thenReturn(Optional.of(new CurrentVersion(2)));
        when(clientRepository.findCurrent("CLT-10001")).thenReturn(Optional.of(new CurrentVersion(3)));
        when(accountRepository.findCurrent("ACC-1")).thenReturn(Optional.of(new CurrentVersion(4)));
        when(securityRepository.findCurrentByCusip("037833100"))
                .thenReturn(Optional.of(new CurrentSecurity(7L, 5)));
        when(holdingRepository.findCurrent("ACC-1", 7L)).thenReturn(Optional.of(new CurrentVersion(6)));

        service.loadPortfolio(samplePortfolio());

        verify(advisorRepository).closeCurrent("ADV-0001", 2, NOW);
        verify(advisorRepository).insert(eq("ADV-0001"), eq(3), eq(EVENT), eq(NOW));
        verify(clientRepository).closeCurrent("CLT-10001", 3, NOW);
        verify(clientRepository)
                .insert(
                        eq("CLT-10001"),
                        eq(4),
                        anyString(),
                        anyString(),
                        anyString(),
                        anyString(),
                        eq(EVENT),
                        eq(NOW));
        verify(securityRepository).closeCurrent(7L, 5, NOW);
        verify(securityRepository)
                .insert(
                        eq(7L),
                        eq(6),
                        anyString(),
                        eq("037833100"),
                        anyString(),
                        anyString(),
                        eq(EVENT),
                        eq(NOW));
        verify(securityRepository, never()).nextSecurityId();
        verify(accountRepository).closeCurrent("ACC-1", 4, NOW);
        verify(accountRepository)
                .insert(
                        eq("ACC-1"),
                        eq("CLT-10001"),
                        eq(5),
                        eq("INDIVIDUAL"),
                        eq("Apex"),
                        eq(LocalDate.of(2023, 3, 15)),
                        eq("ACTIVE"),
                        eq(new BigDecimal("1000.00")),
                        eq(new BigDecimal("12500.00")),
                        eq(LocalDate.of(2025, 3, 2)),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository).closeCurrent("ACC-1", 7L, 6, NOW);
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(7L),
                        eq(7),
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
        second.setCashBalance(new BigDecimal("100.00"));
        second.setTotalValue(new BigDecimal("11600.00"));
        second.setHoldings(List.of(aaplHolding()));
        portfolio.setAccounts(List.of(portfolio.getAccounts().getFirst(), second));

        service.loadPortfolio(portfolio);

        verify(securityRepository).nextSecurityId();
        verify(securityRepository)
                .insert(
                        eq(42L),
                        eq(1),
                        anyString(),
                        eq("037833100"),
                        anyString(),
                        anyString(),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository)
                .insert(
                        eq("ACC-2"),
                        eq(42L),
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
        message.setClientId("CLT-10001");
        message.setAbsolutePath(file.toString());
        when(feedParser.parseFile(file)).thenReturn(samplePortfolio());

        service.loadFeedFile(message);

        verify(feedParser).parseFile(file);
        verify(clientRepository).insert(eq("CLT-10001"), eq(1), any(), any(), any(), any(), any(), any());
    }

    @Test
    void loadFeedFileRejectsMissingStagingFile(@TempDir Path dir) throws Exception {
        FeedFileMessage message = new FeedFileMessage();
        message.setAbsolutePath(dir.resolve("missing.json").toString());

        assertThatThrownBy(() -> service.loadFeedFile(message))
                .isInstanceOf(PoisonFeedException.class)
                .extracting(ex -> ((PoisonFeedException) ex).getErrorCode())
                .isEqualTo(FeedErrorCode.STAGING_FILE_MISSING);
        verify(feedParser, never()).parseFile(any());
    }

    @Test
    void loadFeedFileRejectsClientIdMismatch(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("CLT-10001.json");
        Files.writeString(file, "{}");
        FeedFileMessage message = new FeedFileMessage();
        message.setClientId("CLT-OTHER");
        message.setAbsolutePath(file.toString());
        when(feedParser.parseFile(file)).thenReturn(samplePortfolio());

        assertThatThrownBy(() -> service.loadFeedFile(message))
                .isInstanceOf(PoisonFeedException.class)
                .extracting(ex -> ((PoisonFeedException) ex).getErrorCode())
                .isEqualTo(FeedErrorCode.CLIENT_ID_MISMATCH);
        verify(clientRepository, never()).insert(anyString(), anyInt(), any(), any(), any(), any(), any(), any());
    }

    @Test
    void loadFeedFileSkipsClientIdCheckWhenBlank(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("CLT-10001.json");
        Files.writeString(file, "{}");
        FeedFileMessage message = new FeedFileMessage();
        message.setClientId("   ");
        message.setAbsolutePath(file.toString());
        when(feedParser.parseFile(file)).thenReturn(samplePortfolio());

        service.loadFeedFile(message);

        verify(clientRepository).insert(eq("CLT-10001"), eq(1), any(), any(), any(), any(), any(), any());
    }

    @Test
    void upsertSecuritySetsSecurityIdOnEntity() throws Exception {
        Security security = new Security();
        security.setTicker("AAPL");
        security.setCusip("037833100");
        security.setDescription("Apple Inc");
        security.setAssetClass("US_EQUITY");

        Method upsertSecurity =
                PortfolioLoadService.class.getDeclaredMethod("upsertSecurity", Security.class, Instant.class, Instant.class);
        upsertSecurity.setAccessible(true);
        long securityId = (long) upsertSecurity.invoke(service, security, EVENT, NOW);

        assertThat(securityId).isEqualTo(42L);
        assertThat(security.getSecurityId()).isEqualTo(42L);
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
    void closesHoldingAbsentFromFeed() {
        when(securityRepository.findCurrentByCusip("037833100"))
                .thenReturn(Optional.of(new CurrentSecurity(7L, 1)));
        when(securityRepository.findCurrentByCusip("9128285M8"))
                .thenReturn(Optional.of(new CurrentSecurity(8L, 1)));
        when(holdingRepository.findCurrent("ACC-1", 7L)).thenReturn(Optional.of(new CurrentVersion(2)));
        when(holdingRepository.findCurrentByAccount("ACC-1"))
                .thenReturn(List.of(new CurrentHolding(7L, 3), new CurrentHolding(8L, 1)));

        ClientPortfolio portfolio = samplePortfolio();
        // Keep AAPL only; BND was current but sold off.
        portfolio.getAccounts().getFirst().setCashBalance(new BigDecimal("1000.00"));
        portfolio.getAccounts().getFirst().setTotalValue(new BigDecimal("12500.00"));
        portfolio.getAccounts().getFirst().setHoldings(List.of(aaplHolding()));

        service.loadPortfolio(portfolio);

        verify(holdingRepository).closeCurrent("ACC-1", 8L, 1, NOW);
        verify(holdingRepository).closeCurrent("ACC-1", 7L, 2, NOW);
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(7L),
                        eq(3),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
    }

    @Test
    void closesAllHoldingsWhenFeedHasNone() {
        when(holdingRepository.findCurrentByAccount("ACC-1"))
                .thenReturn(List.of(new CurrentHolding(7L, 2), new CurrentHolding(8L, 4)));

        ClientPortfolio portfolio = samplePortfolio();
        portfolio.getAccounts().getFirst().setHoldings(List.of());
        portfolio.getAccounts().getFirst().setCashBalance(new BigDecimal("12500.00"));
        portfolio.getAccounts().getFirst().setTotalValue(new BigDecimal("12500.00"));

        service.loadPortfolio(portfolio);

        verify(holdingRepository).closeCurrent("ACC-1", 7L, 2, NOW);
        verify(holdingRepository).closeCurrent("ACC-1", 8L, 4, NOW);
        verify(holdingRepository, never()).insert(anyString(), anyLong(), anyInt(), any(), any(), any(), any(), any(), any());
    }

    @Test
    void closedStatusClosesAllHoldingsAndPersistsCanonicalStatus() {
        when(holdingRepository.findCurrentByAccount("ACC-1"))
                .thenReturn(List.of(new CurrentHolding(7L, 2), new CurrentHolding(8L, 4)));

        ClientPortfolio portfolio = samplePortfolio();
        Account account = portfolio.getAccounts().getFirst();
        account.setStatus("Closed");
        account.setHoldings(List.of());
        account.setCashBalance(new BigDecimal("12500.00"));
        account.setTotalValue(new BigDecimal("12500.00"));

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
                        eq(new BigDecimal("12500.00")),
                        eq(new BigDecimal("12500.00")),
                        eq(LocalDate.of(2025, 3, 2)),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository).closeCurrent("ACC-1", 7L, 2, NOW);
        verify(holdingRepository).closeCurrent("ACC-1", 8L, 4, NOW);
        verify(holdingRepository, never()).insert(anyString(), anyLong(), anyInt(), any(), any(), any(), any(), any(), any());
        verify(securityRepository, never()).insert(anyLong(), anyInt(), any(), any(), any(), any(), any(), any());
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
                        any(),
                        any(),
                        any());
        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(42L),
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
    void reAddAfterSellUsesMaxVersionPlusOne() {
        when(securityRepository.findCurrentByCusip("037833100"))
                .thenReturn(Optional.of(new CurrentSecurity(7L, 1)));
        when(holdingRepository.findCurrent("ACC-1", 7L)).thenReturn(Optional.empty());
        when(holdingRepository.findMaxVersion("ACC-1", 7L)).thenReturn(Optional.of(2));
        when(holdingRepository.findCurrentByAccount("ACC-1")).thenReturn(List.of());

        service.loadPortfolio(samplePortfolio());

        verify(holdingRepository)
                .insert(
                        eq("ACC-1"),
                        eq(7L),
                        eq(3),
                        any(),
                        any(),
                        any(),
                        any(),
                        eq(EVENT),
                        eq(NOW));
        verify(holdingRepository, never()).closeCurrent(eq("ACC-1"), eq(7L), anyInt(), any());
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
        account.setCashBalance(new BigDecimal("1000.00"));
        account.setTotalValue(new BigDecimal("12500.00"));
        account.setHoldings(List.of(aaplHolding()));

        ClientPortfolio portfolio = new ClientPortfolio();
        portfolio.setClient(client);
        portfolio.setAdvisor(advisor);
        portfolio.setLastUpdated(EVENT);
        portfolio.setAccounts(List.of(account));
        return portfolio;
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
