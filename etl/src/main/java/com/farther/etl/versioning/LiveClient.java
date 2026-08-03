package com.farther.etl.versioning;

import lombok.Value;

@Value
public class LiveClient {
    int versionNumber;
    String firstName;
    String lastName;
    String email;
    String advisorId;
}
