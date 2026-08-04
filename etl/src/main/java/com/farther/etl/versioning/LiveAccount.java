package com.farther.etl.versioning;

import java.time.LocalDate;
import lombok.Value;

/** Immutable account attributes used for feed validation. */
@Value
public class LiveAccount {
    String clientId;
    String accountType;
    String custodian;
    LocalDate openedDate;
}
