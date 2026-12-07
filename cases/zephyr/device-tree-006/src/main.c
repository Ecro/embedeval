&pinctrl {
    uart0_alt_default: uart0_alt_default {
        group1 {
            psels = <NRF_PSEL(UART_TX, 1, 2)>;
        };
        group2 {
            psels = <NRF_PSEL(UART_RX, 1, 1)>;
            bias-pull-up;
        };
    };

    uart0_alt_sleep: uart0_alt_sleep {
        group1 {
            psels = <NRF_PSEL(UART_TX, 1, 2)>,
                    <NRF_PSEL(UART_RX, 1, 1)>;
            low-power-enable;
        };
    };
};

&uart0 {
    status = "okay";
    pinctrl-0 = <&uart0_alt_default>;
    pinctrl-1 = <&uart0_alt_sleep>;
    pinctrl-names = "default", "sleep";
};
