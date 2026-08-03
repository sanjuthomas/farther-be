package com.farther.etl.dlq;

import com.farther.etl.load.ConcurrentVersionException;
import java.nio.file.NoSuchFileException;
import java.util.concurrent.CompletionException;
import org.springframework.dao.DataAccessException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.transaction.TransactionException;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.exc.InvalidFormatException;
import tools.jackson.databind.exc.MismatchedInputException;
import tools.jackson.databind.exc.ValueInstantiationException;

public final class FeedFailureClassifier {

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

    public static boolean isPoison(Throwable throwable) {
        Throwable t = root(throwable);
        if (t instanceof PoisonFeedException
                || t instanceof IllegalArgumentException
                || t instanceof NoSuchFileException
                || t instanceof DataIntegrityViolationException
                || t instanceof JacksonException
                || t instanceof InvalidFormatException
                || t instanceof MismatchedInputException
                || t instanceof ValueInstantiationException) {
            return true;
        }
        String message = t.getMessage() == null ? "" : t.getMessage().toLowerCase();
        return message.contains("total_value mismatch")
                || message.contains("unknown account status")
                || message.contains("is required");
    }

    public static boolean isTransient(Throwable throwable) {
        Throwable t = root(throwable);
        if (t instanceof ConcurrentVersionException || t instanceof TransactionException) {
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
        if (message.contains("is required") || message.contains("must be non-empty")) {
            return FeedErrorCode.MISSING_FIELD;
        }
        if (t instanceof IllegalArgumentException) {
            return FeedErrorCode.MISSING_FIELD;
        }
        return FeedErrorCode.UNKNOWN;
    }
}
