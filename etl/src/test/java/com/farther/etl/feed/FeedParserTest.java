package com.farther.etl.feed;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.farther.etl.entity.Account;
import com.farther.etl.entity.ClientPortfolio;
import com.farther.etl.entity.Holding;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.json.JsonMapper;

class FeedParserTest {

    private static final Instant NOW = Instant.parse("2026-08-04T12:00:00Z");

    private FeedParser parser;

    @BeforeEach
    void setUp() {
        parser = new FeedParser(JsonMapper.builder().build(), Clock.fixed(NOW, ZoneOffset.UTC));
    }

    @Test
    void parseBytesMapsAllFiveEntities() throws Exception {
        ClientPortfolio portfolio = parse(sampleJson());

        assertThat(portfolio.getClient().getClientId()).isEqualTo("CLT-10001");
        assertThat(portfolio.getClient().getFirstName()).isEqualTo("Client0");
        assertThat(portfolio.getClient().getAdvisorId()).isEqualTo("ADV-0001");
        assertThat(portfolio.getAdvisor()).isNotNull();
        assertThat(portfolio.getAdvisor().getAdvisorId()).isEqualTo("ADV-0001");
        assertThat(portfolio.getAccounts()).hasSize(1);

        Account account = portfolio.getAccounts().getFirst();
        assertThat(account.getAccountId()).isEqualTo("ACC-10000");
        assertThat(account.getTotalValue()).isEqualByComparingTo("12500.50");
        assertThat(account.getHoldings()).hasSize(2);

        Holding cash = account.getHoldings().get(0);
        assertThat(cash.getSecurity().getCusip()).isEqualTo("CASHUSD001");
        assertThat(cash.getSecurity().getAssetClass()).isEqualTo("CASH");

        Holding holding = account.getHoldings().get(1);
        assertThat(holding.getSecurity()).isNotNull();
        assertThat(holding.getSecurity().getCusip()).isEqualTo("037833100");
        assertThat(holding.getSecurity().getTicker()).isEqualTo("AAPL");
        assertThat(holding.getSecurity().getAssetClass()).isEqualTo("US_EQUITY");
        assertThat(holding.getMarketValue()).isEqualByComparingTo("11500.00");
    }

    @Test
    void parseBytesUsesPathInValidationErrors(@TempDir Path dir) {
        Path file = dir.resolve("bad.json");

        assertThatThrownBy(
                        () ->
                                parse(
                                        """
                {"advisor_id":"ADV-1","last_updated":"2025-03-02T14:30:00Z","accounts":[{"account_id":"A"}]}
                """,
                                        file))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("client_id is required in " + file);
    }

    @Test
    void rejectsMissingClientId() {
        assertThatThrownBy(
                        () ->
                                parse(
                                        """
                {"advisor_id":"ADV-1","last_updated":"2025-03-02T14:30:00Z","accounts":[{"account_id":"A"}]}
                """))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("client_id");
    }

    @Test
    void rejectsEmptyAccounts() {
        assertThatThrownBy(
                        () ->
                                parse(
                                        """
                {"client_id":"CLT-1","advisor_id":"ADV-1","last_updated":"2025-03-02T14:30:00Z","accounts":[]}
                """))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("accounts");
    }

    @Test
    void rejectsMissingAdvisorAndLastUpdated() {
        assertThatThrownBy(
                        () ->
                                parse(
                                        """
                {"client_id":"CLT-1","accounts":[{"account_id":"A"}]}
                """))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void rejectsNullAccountsList() {
        assertThatThrownBy(
                        () ->
                                parse(
                                        """
                {"client_id":"CLT-1","advisor_id":"ADV-1","last_updated":"2025-03-02T14:30:00Z","accounts":null}
                """))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("accounts must be non-empty");
    }

    @Test
    void rejectsFutureLastUpdated() {
        assertThatThrownBy(
                        () ->
                                parse(
                                        """
                {
                  "client_id": "CLT-1",
                  "advisor_id": "ADV-1",
                  "last_updated": "2026-08-05T00:00:00Z",
                  "accounts": [{"account_id": "A", "status": "ACTIVE", "total_value": 0, "holdings": []}]
                }
                """))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("last_updated must not be in the future")
                .hasMessageContaining("2026-08-05T00:00:00Z");
    }

    @Test
    void acceptsLastUpdatedEqualToClockNow() throws Exception {
        ClientPortfolio portfolio =
                parse(
                        """
                {
                  "client_id": "CLT-1",
                  "advisor_id": "ADV-1",
                  "last_updated": "2026-08-04T12:00:00Z",
                  "accounts": [
                    {
                      "account_id": "ACC-1",
                      "account_type": "INDIVIDUAL",
                      "custodian": "Apex",
                      "opened_date": "2023-03-15",
                      "status": "ACTIVE",
                      "total_value": 0.00,
                      "holdings": []
                    }
                  ]
                }
                """);

        assertThat(portfolio.getLastUpdated()).isEqualTo(NOW);
    }

    @Test
    void hydratesNullHoldingsWithoutError() throws Exception {
        ClientPortfolio portfolio =
                parse(
                        """
                {
                  "client_id": "CLT-1",
                  "advisor_id": "ADV-1",
                  "last_updated": "2025-03-02T14:30:00Z",
                  "accounts": [
                    {
                      "account_id": "ACC-1",
                      "account_type": "INDIVIDUAL",
                      "custodian": "Apex",
                      "opened_date": "2023-03-15",
                      "status": "ACTIVE",
                      "total_value": 0.00,
                      "holdings": null
                    }
                  ]
                }
                """);

        assertThat(portfolio.getAccounts().getFirst().getHoldings()).isNull();
    }

    private ClientPortfolio parse(String json) throws Exception {
        return parse(json, null);
    }

    private ClientPortfolio parse(String json, Path path) throws Exception {
        return parser.parseBytes(json.getBytes(StandardCharsets.UTF_8), path);
    }

    private static String sampleJson() {
        return """
                {
                  "client_id": "CLT-10001",
                  "first_name": "Client0",
                  "last_name": "Example",
                  "email": "client0@example.com",
                  "advisor_id": "ADV-0001",
                  "last_updated": "2025-03-02T14:30:00Z",
                  "accounts": [
                    {
                      "account_id": "ACC-10000",
                      "account_type": "INDIVIDUAL",
                      "custodian": "Apex Clearing",
                      "opened_date": "2023-03-15",
                      "status": "ACTIVE",
                      "total_value": 12500.50,
                      "holdings": [
                        {
                          "ticker": "CASH",
                          "cusip": "CASHUSD001",
                          "description": "Cash or Cash Equivalent",
                          "quantity": 1000.50,
                          "market_value": 1000.50,
                          "cost_basis": 1000.50,
                          "price": 1.00,
                          "asset_class": "CASH"
                        },
                        {
                          "ticker": "AAPL",
                          "cusip": "037833100",
                          "description": "Apple Inc",
                          "quantity": 50,
                          "market_value": 11500.00,
                          "cost_basis": 10000.00,
                          "price": 230.00,
                          "asset_class": "US_EQUITY"
                        }
                      ]
                    }
                  ]
                }
                """;
    }
}
