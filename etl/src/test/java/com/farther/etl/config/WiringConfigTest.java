package com.farther.etl.config;

import static org.assertj.core.api.Assertions.assertThat;

import com.zaxxer.hikari.HikariDataSource;
import io.github.resilience4j.retry.Retry;
import javax.sql.DataSource;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;

class WiringConfigTest {

    @Test
    void dbRetryUsesConfiguredAttempts() {
        EtlProperties properties = new EtlProperties();
        properties.getDbRetry().setMaxAttempts(5);
        properties.getDbRetry().setInitialIntervalMs(1L);
        properties.getDbRetry().setMultiplier(1.0);
        properties.getDbRetry().setRandomizationFactor(0.0);

        Retry retry = new DbRetryConfiguration().dbRetry(properties);
        assertThat(retry.getRetryConfig().getMaxAttempts()).isEqualTo(5);
    }

    @Test
    void dualDatasourcesExposePortfolioAndOpsBeans() {
        DataSourceConfig config = new DataSourceConfig();
        DataSource portfolio =
                config.dataSource("jdbc:postgresql://127.0.0.1:1/farther", "farther", "farther");
        DataSource ops =
                config.opsDataSource(
                        "jdbc:postgresql://127.0.0.1:1/farther_ops", "farther", "farther");

        assertThat(portfolio).isInstanceOf(HikariDataSource.class);
        assertThat(ops).isInstanceOf(HikariDataSource.class);
        assertThat(((HikariDataSource) portfolio).getPoolName()).isEqualTo("etl-portfolio");
        assertThat(((HikariDataSource) ops).getPoolName()).isEqualTo("etl-ops");
        assertThat(((HikariDataSource) portfolio).getJdbcUrl())
                .isEqualTo("jdbc:postgresql://127.0.0.1:1/farther");
        assertThat(((HikariDataSource) portfolio).getUsername()).isEqualTo("farther");
        assertThat(((HikariDataSource) portfolio).getPassword()).isEqualTo("farther");
        assertThat(((HikariDataSource) ops).getJdbcUrl())
                .isEqualTo("jdbc:postgresql://127.0.0.1:1/farther_ops");
        assertThat(((HikariDataSource) ops).getUsername()).isEqualTo("farther");
        assertThat(((HikariDataSource) ops).getPassword()).isEqualTo("farther");
        assertThat(config.jdbcTemplate(portfolio)).isInstanceOf(JdbcTemplate.class);
        assertThat(config.opsJdbcTemplate(ops)).isInstanceOf(JdbcTemplate.class);
        assertThat(config.transactionManager(portfolio))
                .isInstanceOf(PlatformTransactionManager.class);
        assertThat(config.opsTransactionManager(ops))
                .isInstanceOf(PlatformTransactionManager.class);

        ((HikariDataSource) portfolio).close();
        ((HikariDataSource) ops).close();
    }
}
