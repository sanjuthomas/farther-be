package com.farther.etl.versioning;

import java.time.LocalDate;
import lombok.Value;

@Value
public class LiveAccount {
    int versionNumber;
    String clientId;
    String accountType;
    String custodian;
    LocalDate openedDate;
    String status;
    LocalDate asOfDate;
}
