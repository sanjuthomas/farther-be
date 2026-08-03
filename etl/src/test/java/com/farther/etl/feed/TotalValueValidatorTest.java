package com.farther.etl.feed;

import static org.assertj.core.api.Assertions.assertThatCode;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.farther.etl.entity.Account;
import com.farther.etl.entity.Holding;
import java.math.BigDecimal;
import java.util.List;
import org.junit.jupiter.api.Test;

class TotalValueValidatorTest {

    private final TotalValueValidator validator = new TotalValueValidator();

    @Test
    void acceptsMatchingTotalWithinTolerance() {
        // Cash is a holding: 100 + 50 + 50 = 200; feed total 200.01 within ±0.02
        Account account = account("200.01", holding("100.00"), holding("50.00"), holding("50.00"));

        assertThatCode(() -> validator.validate(account)).doesNotThrowAnyException();
    }

    @Test
    void rejectsMismatchBeyondTolerance() {
        Account account = account("300.00", holding("100.00"), holding("50.00"));

        assertThatThrownBy(() -> validator.validate(account))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("total_value mismatch")
                .hasMessageContaining("ACC-1");
    }

    @Test
    void rejectsMissingTotal() {
        Account account = new Account();
        account.setAccountId("ACC-1");
        account.setTotalValue(null);
        account.setHoldings(List.of(holding("1")));

        assertThatThrownBy(() -> validator.validate(account))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("total_value is required");
    }

    @Test
    void acceptsDifferenceExactlyAtTolerance() {
        Account account = account("150.02", holding("100.00"), holding("50.00"));

        assertThatCode(() -> validator.validate(account)).doesNotThrowAnyException();
    }

    @Test
    void rejectsDifferenceJustBeyondTolerance() {
        Account account = account("150.03", holding("100.00"), holding("50.00"));

        assertThatThrownBy(() -> validator.validate(account))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("total_value mismatch");
    }

    @Test
    void treatsNullHoldingsAsEmpty() {
        Account account = new Account();
        account.setAccountId("ACC-1");
        account.setTotalValue(new BigDecimal("0.00"));
        account.setHoldings(null);

        assertThatCode(() -> validator.validate(account)).doesNotThrowAnyException();
    }

    private static Account account(String total, Holding... holdings) {
        Account account = new Account();
        account.setAccountId("ACC-1");
        account.setTotalValue(new BigDecimal(total));
        account.setHoldings(List.of(holdings));
        return account;
    }

    private static Holding holding(String marketValue) {
        Holding holding = new Holding();
        holding.setMarketValue(new BigDecimal(marketValue));
        return holding;
    }
}
