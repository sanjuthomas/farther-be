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

    @JsonProperty("cash_balance")
    private BigDecimal cashBalance;

    @JsonProperty("total_value")
    private BigDecimal totalValue;

    private List<Holding> holdings = new ArrayList<>();
}
