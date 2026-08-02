package com.farther.etl.entity;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import com.fasterxml.jackson.annotation.JsonUnwrapped;
import java.math.BigDecimal;
import lombok.Data;

@Data
@JsonIgnoreProperties(ignoreUnknown = true)
public class Holding {

    @JsonUnwrapped
    private Security security = new Security();

    private BigDecimal quantity;

    @JsonProperty("market_value")
    private BigDecimal marketValue;

    @JsonProperty("cost_basis")
    private BigDecimal costBasis;

    private BigDecimal price;
}
