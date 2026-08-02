package com.farther.etl.versioning;

import lombok.Value;

@Value
public class CurrentSecurity {
    long securityId;
    int versionNumber;
}
