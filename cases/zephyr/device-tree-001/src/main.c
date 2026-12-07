&i2c0 {
    status = "okay";

    bmp388@76 {
        compatible = "bosch,bmp388";
        reg = <0x76>;
        int-gpios = <&gpio0 15 GPIO_ACTIVE_LOW>;
        status = "okay";
    };
};
