/ {
    transceiver0: can-phy0 {
        compatible = "microchip,mcp2562fd", "can-transceiver-gpio";
        standby-gpios = <&gpiob 4 GPIO_ACTIVE_HIGH>;
        max-bitrate = <8000000>;
        #phy-cells = <0>;
    };
};

&fdcan1 {
    status = "okay";
    bitrate = <125000>;
    sample-point = <875>;
    phys = <&transceiver0>;
};
