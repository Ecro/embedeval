&dma1 {
    status = "okay";
};

&dmamux1 {
    status = "okay";
};

&usart1 {
    dmas = <&dmamux1 0 25 STM32_DMA_PERIPH_TX>,
           <&dmamux1 1 24 STM32_DMA_PERIPH_RX>;
    dma-names = "tx", "rx";
    status = "okay";
};
