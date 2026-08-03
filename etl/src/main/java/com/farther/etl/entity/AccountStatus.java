package com.farther.etl.entity;

import java.util.Locale;

/**
 * Canonical account operational/verification status persisted in {@code portfolio.account.status}.
 *
 * <p>Soft holds ({@link #PENDING}, {@link #UPDATING}, {@link #INACTIVE}, {@link #SUSPENDED}) keep
 * holdings per the feed snapshot. {@link #CLOSED} is end-of-life: custodian should send an empty
 * book; ETL closes any remaining current holdings.
 */
public enum AccountStatus {
    ACTIVE,
    PENDING,
    UPDATING,
    INACTIVE,
    SUSPENDED,
    CLOSED;

    /**
     * Normalize a feed status string to a canonical value.
     *
     * @throws IllegalArgumentException if blank or unknown (DLQ later; fail the load for now)
     */
    public static AccountStatus fromFeed(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new IllegalArgumentException("account status is required");
        }
        String key = raw.trim().toUpperCase(Locale.ROOT).replace('-', '_').replace(' ', '_');
        // Collapse repeated underscores from odd spacing
        while (key.contains("__")) {
            key = key.replace("__", "_");
        }
        return switch (key) {
            case "ACTIVE" -> ACTIVE;
            case "PENDING", "UNDER_REVIEW" -> PENDING;
            case "UPDATING", "ACCOUNT_UPDATED" -> UPDATING;
            case "INACTIVE", "RESTRICTED" -> INACTIVE;
            case "SUSPENDED" -> SUSPENDED;
            case "CLOSED" -> CLOSED;
            default ->
                    throw new IllegalArgumentException(
                            "Unknown account status '"
                                    + raw
                                    + "'. Accepted: ACTIVE, PENDING, "
                                    + "UPDATING, INACTIVE, SUSPENDED, CLOSED (plus aliases Under Review, "
                                    + "Account Updated, Restricted)");
        };
    }

    public boolean isClosed() {
        return this == CLOSED;
    }
}
