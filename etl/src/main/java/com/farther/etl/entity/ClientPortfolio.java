package com.farther.etl.entity;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import com.fasterxml.jackson.annotation.JsonUnwrapped;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import lombok.Data;

/**
 * Aggregate root for one client feed file: advisor, client, accounts, and nested holdings/securities.
 */
@Data
@JsonIgnoreProperties(ignoreUnknown = true)
public class ClientPortfolio {

    @JsonUnwrapped
    private Client client = new Client();

    /** Populated after parse from {@link Client#getAdvisorId()}. */
    private Advisor advisor;

    @JsonProperty("last_updated")
    private Instant lastUpdated;

    private List<Account> accounts = new ArrayList<>();
}
