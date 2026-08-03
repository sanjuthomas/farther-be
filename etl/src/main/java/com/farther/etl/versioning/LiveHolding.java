package com.farther.etl.versioning;

import lombok.Value;

@Value
public class LiveHolding {
    long securityId;
    int versionNumber;
}
