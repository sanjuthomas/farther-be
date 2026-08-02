package com.farther.etl.versioning;

import lombok.Value;

@Value
public class CurrentHolding {
    long securityId;
    int versionNumber;
}
