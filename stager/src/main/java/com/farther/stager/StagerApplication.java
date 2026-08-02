package com.farther.stager;

import com.farther.stager.config.StagerProperties;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.scheduling.annotation.EnableScheduling;

@SpringBootApplication
@EnableScheduling
@EnableConfigurationProperties(StagerProperties.class)
public class StagerApplication {

    public static void main(String[] args) {
        SpringApplication.run(StagerApplication.class, args);
    }
}
