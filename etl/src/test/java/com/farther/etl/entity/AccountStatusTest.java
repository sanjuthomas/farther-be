package com.farther.etl.entity;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

class AccountStatusTest {

    @ParameterizedTest
    @CsvSource({
        "ACTIVE, ACTIVE",
        "active, ACTIVE",
        "Pending, PENDING",
        "Under Review, PENDING",
        "under_review, PENDING",
        "Account Updated, UPDATING",
        "UPDATING, UPDATING",
        "Inactive, INACTIVE",
        "Restricted, INACTIVE",
        "Suspended, SUSPENDED",
        "Closed, CLOSED",
    })
    void fromFeedNormalizesAliases(String raw, AccountStatus expected) {
        assertThat(AccountStatus.fromFeed(raw)).isEqualTo(expected);
    }

    @Test
    void fromFeedRejectsUnknown() {
        assertThatThrownBy(() -> AccountStatus.fromFeed("FROZEN"))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("Unknown account status");
    }

    @Test
    void fromFeedRejectsBlank() {
        assertThatThrownBy(() -> AccountStatus.fromFeed("  "))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("required");
    }

    @Test
    void closedFlag() {
        assertThat(AccountStatus.CLOSED.isClosed()).isTrue();
        assertThat(AccountStatus.SUSPENDED.isClosed()).isFalse();
    }
}
