package com.farther.etl.feed;

import com.farther.etl.entity.Advisor;
import com.farther.etl.entity.Client;
import com.farther.etl.entity.ClientPortfolio;
import com.farther.etl.entity.Holding;
import com.farther.etl.entity.Security;
import java.io.IOException;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Instant;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.PropertyNamingStrategies;

@Component
public class FeedParser {

    private final ObjectMapper mapper;
    private final Clock clock;

    public FeedParser(ObjectMapper objectMapper, Clock clock) {
        this.mapper =
                objectMapper
                        .rebuild()
                        .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                        .build();
        this.clock = clock;
    }

    public ClientPortfolio parseBytes(byte[] bytes, Path path) throws IOException {
        ClientPortfolio portfolio = mapper.readValue(bytes, ClientPortfolio.class);
        return finalize(portfolio, path);
    }

    private ClientPortfolio finalize(ClientPortfolio portfolio, Path path) {
        hydrate(portfolio);
        validate(portfolio, path);
        return portfolio;
    }

    private static void hydrate(ClientPortfolio portfolio) {
        if (portfolio.getClient() == null) {
            portfolio.setClient(new Client());
        }
        Client client = portfolio.getClient();
        if (client.getAdvisorId() != null && !client.getAdvisorId().isBlank()) {
            Advisor advisor = new Advisor();
            advisor.setAdvisorId(client.getAdvisorId());
            portfolio.setAdvisor(advisor);
        }
        if (portfolio.getAccounts() == null) {
            return;
        }
        for (var account : portfolio.getAccounts()) {
            if (account.getHoldings() == null) {
                continue;
            }
            for (Holding holding : account.getHoldings()) {
                if (holding.getSecurity() == null) {
                    holding.setSecurity(new Security());
                }
            }
        }
    }

    private void validate(ClientPortfolio portfolio, Path path) {
        Client client = portfolio.getClient();
        if (client.getClientId() == null || client.getClientId().isBlank()) {
            throw new IllegalArgumentException("client_id is required" + pathSuffix(path));
        }
        if (portfolio.getAdvisor() == null
                || portfolio.getAdvisor().getAdvisorId() == null
                || portfolio.getAdvisor().getAdvisorId().isBlank()) {
            throw new IllegalArgumentException("advisor_id is required" + pathSuffix(path));
        }
        if (portfolio.getLastUpdated() == null) {
            throw new IllegalArgumentException("last_updated is required" + pathSuffix(path));
        }
        Instant now = clock.instant();
        if (portfolio.getLastUpdated().isAfter(now)) {
            throw new IllegalArgumentException(
                    "last_updated must not be in the future (got "
                            + portfolio.getLastUpdated()
                            + ", now="
                            + now
                            + ")"
                            + pathSuffix(path));
        }
        if (portfolio.getAccounts() == null || portfolio.getAccounts().isEmpty()) {
            throw new IllegalArgumentException("accounts must be non-empty" + pathSuffix(path));
        }
    }

    private static String pathSuffix(Path path) {
        return path == null ? "" : " in " + path;
    }
}
