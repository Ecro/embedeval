&spi1 {
    status = "okay";

    ext_flash: flash@0 {
        compatible = "jedec,spi-nor";
        reg = <0>;
        spi-max-frequency = <1000000>;
        /* jedec,spi-nor "size" is in bits: 1 MiB = 8 Mbit */
        size = <0x800000>;
        status = "okay";
    };
};
