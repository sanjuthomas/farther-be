package com.farther.etl.versioning;

import lombok.Value;

/** Live (open-version) account id for a client, used for full-feed coverage checks. */
@Value
public class LiveClientAccount {
    String accountId;
}
