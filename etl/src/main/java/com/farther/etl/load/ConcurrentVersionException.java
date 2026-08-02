package com.farther.etl.load;

public class ConcurrentVersionException extends RuntimeException {

    public ConcurrentVersionException(String message) {
        super(message);
    }
}
