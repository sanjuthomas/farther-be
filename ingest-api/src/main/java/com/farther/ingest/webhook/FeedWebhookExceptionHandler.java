package com.farther.ingest.webhook;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.FieldError;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@RestControllerAdvice
public class FeedWebhookExceptionHandler {

    @ExceptionHandler(ChecksumMismatchException.class)
    ResponseEntity<FeedArrivedResponse> handleChecksumMismatch(ChecksumMismatchException ex) {
        return ResponseEntity.status(HttpStatus.UNPROCESSABLE_ENTITY)
                .body(FeedArrivedResponse.rejected(ex.eventId(), ex.getMessage()));
    }

    @ExceptionHandler(FeedZipTooLargeException.class)
    ResponseEntity<FeedArrivedResponse> handleZipTooLarge(FeedZipTooLargeException ex) {
        return ResponseEntity.status(HttpStatus.CONTENT_TOO_LARGE)
                .body(FeedArrivedResponse.rejected(ex.eventId(), ex.getMessage()));
    }

    @ExceptionHandler({
        FeedFileNotFoundException.class,
        FeedFileReadException.class,
        DuplicateFeedPathException.class,
        DuplicateEventIdException.class,
        FeedPathNotAllowedException.class
    })
    ResponseEntity<FeedArrivedResponse> handleInvalidInput(FeedVerificationException ex) {
        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(FeedArrivedResponse.rejected(ex.eventId(), ex.getMessage()));
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    ResponseEntity<FeedArrivedResponse> handleValidation(MethodArgumentNotValidException ex) {
        String message =
                ex.getBindingResult().getFieldErrors().stream()
                        .findFirst()
                        .map(FieldError::getDefaultMessage)
                        .orElse("Invalid input");

        Object target = ex.getBindingResult().getTarget();
        String eventId = null;
        if (target instanceof FeedArrivedRequest request) {
            eventId = request.eventId();
        }

        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(FeedArrivedResponse.rejected(eventId, message));
    }
}
