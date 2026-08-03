package com.farther.etl.config;

import com.zaxxer.hikari.HikariDataSource;
import javax.sql.DataSource;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Primary;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.transaction.PlatformTransactionManager;

@Configuration
public class DataSourceConfig {

    @Bean
    @Primary
    public DataSource dataSource(
            @Value("${spring.datasource.url}") String url,
            @Value("${spring.datasource.username}") String username,
            @Value("${spring.datasource.password}") String password) {
        return hikari(url, username, password, "portfolio");
    }

    @Bean(name = "opsDataSource")
    public DataSource opsDataSource(
            @Value("${etl.ops-datasource.url}") String url,
            @Value("${etl.ops-datasource.username}") String username,
            @Value("${etl.ops-datasource.password}") String password) {
        return hikari(url, username, password, "ops");
    }

    private static DataSource hikari(
            String url, String username, String password, String poolName) {
        HikariDataSource ds = new HikariDataSource();
        ds.setJdbcUrl(url);
        ds.setUsername(username);
        ds.setPassword(password);
        ds.setPoolName("etl-" + poolName);
        return ds;
    }

    @Bean
    @Primary
    public JdbcTemplate jdbcTemplate(DataSource dataSource) {
        return new JdbcTemplate(dataSource);
    }

    @Bean(name = "opsJdbcTemplate")
    public JdbcTemplate opsJdbcTemplate(@Qualifier("opsDataSource") DataSource opsDataSource) {
        return new JdbcTemplate(opsDataSource);
    }

    @Bean
    @Primary
    public PlatformTransactionManager transactionManager(DataSource dataSource) {
        return new DataSourceTransactionManager(dataSource);
    }

    @Bean(name = "opsTransactionManager")
    public PlatformTransactionManager opsTransactionManager(
            @Qualifier("opsDataSource") DataSource opsDataSource) {
        return new DataSourceTransactionManager(opsDataSource);
    }
}
