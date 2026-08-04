package com.farther.etl.dlq;

import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.DuplicatePayloadException;
import java.nio.file.NoSuchFileException;
import java.sql.SQLException;
import java.util.concurrent.CompletionException;
import org.springframework.dao.DataAccessException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.transaction.TransactionException;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.exc.InvalidFormatException;
import tools.jackson.databind.exc.MismatchedInputException;
import tools.jackson.databind.exc.ValueInstantiationException;

public final class FeedFailureClassifier {

    /** Postgres unique_violation — concurrent day-version / natural-key inserts. */
    private static final String PG_UNIQUE_VIOLATION = "23505";

    private FeedFailureClassifier() {}

    public static Throwable root(Throwable throwable) {
        Throwable current = throwable;
        while (current.getCause() != null
                && current.getCause() != current
                && (current instanceof CompletionException
                        || current instanceof java.util.concurrent.ExecutionException
                        || current.getClass().getName().contains("UndeclaredThrowable"))) {
            current = current.getCause();
        }
        // Prefer deepest meaningful cause for wrapped Spring/Jackson failures
        Throwable deepest = current;
        while (deepest.getCause() != null && deepest.getCause() != deepest) {
            Throwable next = deepest.getCause();
            if (next instanceof PoisonFeedException
                    || next instanceof DuplicatePayloadException
                    || next instanceof IllegalArgumentException
                    || next instanceof JacksonException
                    || next instanceof NoSuchFileException
                    || next instanceof ConcurrentVersionException
                    || next instanceof DataAccessException
                    || next instanceof TransactionException) {
                deepest = next;
            } else {
                break;
            }
        }
        return deepest;
    }

    public static boolean isDuplicatePayload(Throwable throwable) {
        return root(throwable) instanceof DuplicatePayloadException;
    }

    public static boolean isPoison(Throwable throwable) {
        Throwable t = root(throwable);
        if (t instanceof DuplicatePayloadException || isUniqueViolation(t)) {
            return false;
        }
        if (t instanceof PoisonFeedException
                || t instanceof IllegalArgumentException
                || t instanceof NoSuchFileException
                || t instanceof JacksonException
                || t instanceof InvalidFormatException
                || t instanceof MismatchedInputException
                || t instanceof ValueInstantiationException) {
            return true;
        }
        String message = t.getMessage() == null ? "" : t.getMessage().toLowerCase();
        return message.contains("total_value mismatch")
                || message.contains("unknown account status")
                || message.contains("must not be in the future")
                || message.contains("is required");
    }

    public static boolean isTransient(Throwable throwable) {
        Throwable t = root(throwable);
        // Already-applied payload is idempotent success — not a retryable transient.
        if (t instanceof DuplicatePayloadException) {
            return false;
        }
        if (t instanceof ConcurrentVersionException
                || t instanceof DuplicateKeyException
                || t instanceof TransactionException
                || isUniqueViolation(t)) {
            return true;
        }
        if (t instanceof DataAccessException && !(t instanceof DataIntegrityViolationException)) {
            return true;
        }
        return false;
    }

    public static FeedErrorCode errorCode(Throwable throwable) {
        Throwable t = root(throwable);
        if (t instanceof PoisonFeedException poison) {
            return poison.getErrorCode();
        }
        if (t instanceof NoSuchFileException) {
            return FeedErrorCode.STAGING_FILE_MISSING;
        }
        if (t instanceof DataIntegrityViolationException) {
            return FeedErrorCode.DATA_INTEGRITY;
        }
        if (t instanceof InvalidFormatException || t instanceof MismatchedInputException) {
            return FeedErrorCode.TYPE_MISMATCH;
        }
        if (t instanceof JacksonException) {
            return FeedErrorCode.MALFORMED_JSON;
        }
        String message = t.getMessage() == null ? "" : t.getMessage();
        if (message.contains("total_value mismatch")) {
            return FeedErrorCode.TOTAL_VALUE;
        }
        if (message.contains("Unknown account status")) {
            return FeedErrorCode.UNKNOWN_STATUS;
        }
        if (message.contains("must not be in the future")) {
            return FeedErrorCode.FUTURE_LAST_UPDATED;
        }
        if (message.contains("is required") || message.contains("must be non-empty")) {
            return FeedErrorCode.MISSING_FIELD;
        }
        if (t instanceof IllegalArgumentException) {
            return FeedErrorCode.MISSING_FIELD;
        }
        return FeedErrorCode.UNKNOWN;
    }

    /** True for Postgres unique_violation (23505) or Spring {@link DuplicateKeyException}. */
    public static boolean isUniqueViolation(Throwable throwable) {
        Throwable current = throwable;
        while (current != null) {
            if (current instanceof DuplicateKeyException) {
                return true;
            }
            if (current instanceof SQLException sql
                    && PG_UNIQUE_VIOLATION.equals(sql.getSQLState())) {
                return true;
            }
            current = current.getCause();
        }
        return false;
    }
}
