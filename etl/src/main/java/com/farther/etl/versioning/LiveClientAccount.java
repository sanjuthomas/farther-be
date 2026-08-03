package com.farther.etl.versioning;

import lombok.Value;

/** Live (open-version) account row for a client, used for full-feed coverage checks. */
@Value
public class LiveClientAccount {
    String accountId;
    String status;
}
