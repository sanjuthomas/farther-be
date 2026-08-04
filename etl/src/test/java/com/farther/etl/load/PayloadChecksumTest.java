package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class PayloadChecksumTest {

    @Test
    void sha256HexIsStableForSameBytes() {
        byte[] payload = "{\"client_id\":\"CLT-1\"}".getBytes();
        assertThat(PayloadChecksum.sha256Hex(payload))
                .isEqualTo(PayloadChecksum.sha256Hex(payload))
                .hasSize(64)
                .matches("[0-9a-f]{64}");
    }

    @Test
    void sha256HexDiffersWhenBytesDiffer() {
        assertThat(PayloadChecksum.sha256Hex("a".getBytes()))
                .isNotEqualTo(PayloadChecksum.sha256Hex("b".getBytes()));
    }
}
