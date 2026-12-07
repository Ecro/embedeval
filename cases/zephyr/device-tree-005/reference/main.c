/ {
    zephyr,user {
        ctrl-gpios = <&gpio0 4 GPIO_ACTIVE_HIGH>,
                     <&gpio0 5 GPIO_ACTIVE_LOW>;
    };
};

&i2c0 {
    status = "okay";

    bme680@77 {
        compatible = "bosch,bme680";
        reg = <0x77>;
        status = "okay";
    };
};

&spi1 {
    status = "okay";

    ext_flash: flash@0 {
        compatible = "jedec,spi-nor";
        reg = <0>;
        spi-max-frequency = <8000000>;
        /* jedec,spi-nor "size" is in bits: 2 MiB = 16 Mbit */
        size = <0x1000000>;
        status = "okay";
    };
};
