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
    void singleDatasourceExposesJdbcAndTxBeans() {
        DataSourceConfig config = new DataSourceConfig();
        DataSource ds =
                config.dataSource("jdbc:postgresql://127.0.0.1:1/farther", "farther", "farther");

        assertThat(ds).isInstanceOf(HikariDataSource.class);
        assertThat(((HikariDataSource) ds).getPoolName()).isEqualTo("etl-farther");
        assertThat(((HikariDataSource) ds).getJdbcUrl())
                .isEqualTo("jdbc:postgresql://127.0.0.1:1/farther");
        assertThat(((HikariDataSource) ds).getUsername()).isEqualTo("farther");
        assertThat(((HikariDataSource) ds).getPassword()).isEqualTo("farther");
        assertThat(config.jdbcTemplate(ds)).isInstanceOf(JdbcTemplate.class);
        assertThat(config.transactionManager(ds)).isInstanceOf(PlatformTransactionManager.class);

        ((HikariDataSource) ds).close();
    }
}
