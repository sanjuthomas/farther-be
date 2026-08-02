package com.farther.etl.feed;

import com.farther.etl.entity.Account;
import com.farther.etl.entity.Holding;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.List;
import org.springframework.stereotype.Component;

@Component
public class TotalValueValidator {

    private static final BigDecimal TOLERANCE = new BigDecimal("0.02");

    public void validate(Account account) {
        if (account.getCashBalance() == null || account.getTotalValue() == null) {
            throw new IllegalArgumentException(
                    "cash_balance and total_value are required for account " + account.getAccountId());
        }
        List<Holding> holdings = account.getHoldings() == null ? List.of() : account.getHoldings();
        BigDecimal holdingsSum = holdings.stream()
                .map(h -> h.getMarketValue() == null ? BigDecimal.ZERO : h.getMarketValue())
                .reduce(BigDecimal.ZERO, BigDecimal::add);
        BigDecimal expected = account.getCashBalance().add(holdingsSum).setScale(2, RoundingMode.HALF_UP);
        BigDecimal actual = account.getTotalValue().setScale(2, RoundingMode.HALF_UP);
        if (expected.subtract(actual).abs().compareTo(TOLERANCE) > 0) {
            throw new IllegalArgumentException(
                    "total_value mismatch for account "
                            + account.getAccountId()
                            + ": feed="
                            + actual
                            + " expected="
                            + expected);
        }
    }
}
