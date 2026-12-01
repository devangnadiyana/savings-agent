package co.uk.savingsagent.domain;

import java.math.BigDecimal;
import java.math.RoundingMode;

/** Pounds sterling as whole pence. Immutable. Never negative. */
public record Money(long pence) implements Comparable<Money> {

    public static final Money ZERO = new Money(0);

    public Money {
        if (pence < 0) {
            throw new IllegalArgumentException("Money cannot be negative: " + pence + " pence");
        }
    }

    /** Parses "1234.56". Rejects fractions of a penny such as "1.234". */
    public static Money of(String pounds) {
        BigDecimal exact = new BigDecimal(pounds).setScale(2, RoundingMode.UNNECESSARY);
        return new Money(exact.movePointRight(2).longValueExact());
    }

    public static Money ofPence(long pence) {
        return new Money(pence);
    }

    public Money plus(Money other) {
        return new Money(Math.addExact(pence, other.pence));
    }

    /** Fails if the result would be negative. */
    public Money minus(Money other) {
        return new Money(Math.subtractExact(pence, other.pence));
    }

    /**
     * Multiplies by a factor such as 0.045 for 4.5% and rounds to the nearest
     * penny. An exact half penny goes to the even penny, so 12.5p becomes 12p
     * and 17.5p becomes 18p. Fails if the factor is negative.
     */
    public Money times(BigDecimal factor) {
        if (factor.signum() < 0) {
            throw new IllegalArgumentException("Factor cannot be negative: " + factor);
        }
        BigDecimal exactPence = BigDecimal.valueOf(pence).multiply(factor);
        return new Money(exactPence.setScale(0, RoundingMode.HALF_EVEN).longValueExact());
    }

    public boolean isGreaterThan(Money other) {
        return pence > other.pence;
    }

    public boolean isLessThan(Money other) {
        return pence < other.pence;
    }

    public static Money min(Money a, Money b) {
        return a.pence <= b.pence ? a : b;
    }

    public BigDecimal asPounds() {
        return BigDecimal.valueOf(pence, 2);
    }

    @Override
    public int compareTo(Money other) {
        return Long.compare(pence, other.pence);
    }

    @Override
    public String toString() {
        return "£" + asPounds().toPlainString();
    }
}
