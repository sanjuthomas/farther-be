package com.farther.etl.entity;

import com.fasterxml.jackson.annotation.JsonIgnore;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.Data;

@Data
@JsonIgnoreProperties(ignoreUnknown = true)
public class Security {

    /** Stable id assigned during load (from current row or security_id_seq). */
    @JsonIgnore
    private Long securityId;

    private String ticker;
    private String cusip;
    private String description;

    @JsonProperty("asset_class")
    private String assetClass;
}
