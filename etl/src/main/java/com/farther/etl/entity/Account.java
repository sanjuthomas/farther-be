package com.farther.etl.entity;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import lombok.Data;

@Data
@JsonIgnoreProperties(ignoreUnknown = true)
public class Account {

    @JsonProperty("account_id")
    private String accountId;

    @JsonProperty("account_type")
    private String accountType;

    private String custodian;

    @JsonProperty("opened_date")
    private LocalDate openedDate;

    private String status;

    /**
     * Feed checksum only — not persisted. Must equal sum(holdings.market_value) within ±0.02 (cash
     * is a holding with asset_class=CASH).
     */
    @JsonProperty("total_value")
    private BigDecimal totalValue;

    private List<Holding> holdings = new ArrayList<>();
}
