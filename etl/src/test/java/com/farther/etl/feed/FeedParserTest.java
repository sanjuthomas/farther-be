package com.farther.etl.feed;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.farther.etl.entity.Account;
import com.farther.etl.entity.ClientPortfolio;
import com.farther.etl.entity.Holding;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class FeedParserTest {

    private FeedParser parser;

    @BeforeEach
    void setUp() {
        parser = new FeedParser();
    }

    @Test
    void parseJsonMapsAllFiveEntities() {
        ClientPortfolio portfolio = parser.parseJson(sampleJson());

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
    void parseFileReadsFromDisk(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("CLT-10001.json");
        Files.writeString(file, sampleJson());

        ClientPortfolio portfolio = parser.parseFile(file);

        assertThat(portfolio.getClient().getClientId()).isEqualTo("CLT-10001");
        assertThat(portfolio.getAccounts()).hasSize(1);
    }

    @Test
    void rejectsMissingClientId() {
        assertThatThrownBy(
                        () ->
                                parser.parseJson(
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
                                parser.parseJson(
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
                                parser.parseJson(
                                        """
                {"client_id":"CLT-1","accounts":[{"account_id":"A"}]}
                """))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void rejectsNullAccountsList() {
        assertThatThrownBy(
                        () ->
                                parser.parseJson(
                                        """
                {"client_id":"CLT-1","advisor_id":"ADV-1","last_updated":"2025-03-02T14:30:00Z","accounts":null}
                """))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("accounts must be non-empty");
    }

    @Test
    void hydratesNullHoldingsWithoutError() {
        ClientPortfolio portfolio =
                parser.parseJson(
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

    @Test
    void validationErrorsIncludeFilePath(@TempDir Path dir) throws Exception {
        Path file = dir.resolve("bad.json");
        Files.writeString(
                file,
                """
                {"advisor_id":"ADV-1","last_updated":"2025-03-02T14:30:00Z","accounts":[{"account_id":"A"}]}
                """);

        assertThatThrownBy(() -> parser.parseFile(file))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("client_id is required in " + file);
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
