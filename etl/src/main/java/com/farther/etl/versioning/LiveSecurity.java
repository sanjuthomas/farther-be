package com.farther.etl.versioning;

import lombok.Value;

@Value
public class LiveSecurity {
    long securityId;
    int versionNumber;
}
