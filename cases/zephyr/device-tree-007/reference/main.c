&clk_hsi {
    status = "okay";
};

&usart1 {
    clocks = <&rcc STM32_CLOCK(APB2, 14U)>,
             <&rcc STM32_SRC_HSI USART1_SEL(2)>;
    status = "okay";
};
