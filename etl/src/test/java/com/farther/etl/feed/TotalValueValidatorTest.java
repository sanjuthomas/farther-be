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
        Account account = account(
                "100.00",
                "200.01",
                holding("50.00"),
                holding("50.00"));

        assertThatCode(() -> validator.validate(account)).doesNotThrowAnyException();
    }

    @Test
    void rejectsMismatchBeyondTolerance() {
        Account account = account("100.00", "300.00", holding("50.00"));

        assertThatThrownBy(() -> validator.validate(account))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("total_value mismatch")
                .hasMessageContaining("ACC-1");
    }

    @Test
    void rejectsMissingCashOrTotal() {
        Account account = new Account();
        account.setAccountId("ACC-1");
        account.setCashBalance(null);
        account.setTotalValue(new BigDecimal("1"));

        assertThatThrownBy(() -> validator.validate(account))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("cash_balance");
    }

    @Test
    void acceptsDifferenceExactlyAtTolerance() {
        Account account = account("100.00", "150.02", holding("50.00"));

        assertThatCode(() -> validator.validate(account)).doesNotThrowAnyException();
    }

    @Test
    void rejectsDifferenceJustBeyondTolerance() {
        Account account = account("100.00", "150.03", holding("50.00"));

        assertThatThrownBy(() -> validator.validate(account))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("total_value mismatch");
    }

    @Test
    void treatsNullHoldingsAsEmpty() {
        Account account = new Account();
        account.setAccountId("ACC-1");
        account.setCashBalance(new BigDecimal("100.00"));
        account.setTotalValue(new BigDecimal("100.00"));
        account.setHoldings(null);

        assertThatCode(() -> validator.validate(account)).doesNotThrowAnyException();
    }

    private static Account account(String cash, String total, Holding... holdings) {
        Account account = new Account();
        account.setAccountId("ACC-1");
        account.setCashBalance(new BigDecimal(cash));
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
