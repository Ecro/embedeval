"""Tests for the devicetree overlay helpers in check_utils."""

from __future__ import annotations

import pytest

from embedeval.check_utils import (
    dt_int,
    dt_node_bodies,
    dt_property_cells,
    dt_string_values,
)

OVERLAY = """
/ {
    zephyr,user {
        ctrl-gpios = <&gpio0 4 GPIO_ACTIVE_HIGH>,
                     <&gpio0 5 GPIO_ACTIVE_LOW>;
    };
};

&spi1 {
    status = "okay";
    /* chip select 0 */
    ext_flash: flash@0 {
        compatible = "jedec,spi-nor";
        reg = <0>;
        size = <DT_SIZE_M(8)>;
    };
};

&usart1 {
    dmas = <&dmamux1 0 25 (STM32_DMA_PERIPH_TX | STM32_DMA_PRIORITY_HIGH)>,
           <&dmamux1 1 24 STM32_DMA_PERIPH_RX>;
    dma-names = "tx", "rx";
};
"""


class TestDtInt:
    @pytest.mark.parametrize(
        ("expr", "value"),
        [
            ("0x800000", 8388608),
            ("8388608", 8388608),
            ("DT_SIZE_M(8)", 8388608),
            ("DT_SIZE_K(1024)", 1048576),
            ("(8 * 1024 * 1024)", 8388608),
            ("DT_FREQ_M(16)", 16000000),
            ("14U", 14),
        ],
    )
    def test_values(self, expr: str, value: int) -> None:
        assert dt_int(expr) == value

    @pytest.mark.parametrize(
        "expr", ["", "&gpio0", "GPIO_ACTIVE_LOW", "9**9**9", "abc", "1 +"]
    )
    def test_rejects(self, expr: str) -> None:
        assert dt_int(expr) is None


class TestDtNodes:
    def test_label_reference(self) -> None:
        bodies = dt_node_bodies(OVERLAY, "&spi1")
        assert len(bodies) == 1
        assert "jedec,spi-nor" in bodies[0]

    def test_node_name_with_unit_address(self) -> None:
        (body,) = dt_node_bodies(OVERLAY, "flash")
        assert "reg = <0>" in body

    def test_node_name_with_comma(self) -> None:
        (body,) = dt_node_bodies(OVERLAY, "zephyr,user")
        assert "ctrl-gpios" in body

    def test_missing(self) -> None:
        assert dt_node_bodies(OVERLAY, "&spi0") == []

    def test_comment_is_not_a_node(self) -> None:
        assert dt_node_bodies("/* &spi0 { */\n", "&spi0") == []


class TestDtProperties:
    def test_cells_two_groups(self) -> None:
        cells = dt_property_cells(OVERLAY, "ctrl-gpios")
        assert cells == [
            ["&gpio0", "4", "GPIO_ACTIVE_HIGH"],
            ["&gpio0", "5", "GPIO_ACTIVE_LOW"],
        ]

    def test_parenthesised_cell_is_one_cell(self) -> None:
        cells = dt_property_cells(OVERLAY, "dmas")
        assert cells is not None
        assert cells[0] == [
            "&dmamux1",
            "0",
            "25",
            "(STM32_DMA_PERIPH_TX | STM32_DMA_PRIORITY_HIGH)",
        ]
        assert cells[1][2] == "24"

    def test_macro_cell(self) -> None:
        assert dt_property_cells(OVERLAY, "size") == [["DT_SIZE_M(8)"]]

    def test_absent(self) -> None:
        assert dt_property_cells(OVERLAY, "clocks") is None

    def test_prop_name_is_not_a_suffix(self) -> None:
        # "names" must not match inside "dma-names" / "pinctrl-names"
        assert dt_string_values(OVERLAY, "names") is None

    def test_strings(self) -> None:
        assert dt_string_values(OVERLAY, "dma-names") == ["tx", "rx"]


class TestDtChildren:
    def test_strip_children(self) -> None:
        from embedeval.check_utils import dt_strip_children

        (body,) = dt_node_bodies(OVERLAY, "&spi1")
        own = dt_strip_children(body)
        assert 'status = "okay"' in own
        assert "jedec" not in own

    def test_status_of_parent_not_child(self) -> None:
        from embedeval.check_utils import dt_node_status_okay

        child_only = '&spi1 {\n  flash@0 {\n    status = "okay";\n  };\n};\n'
        assert not dt_node_status_okay(child_only, "&spi1")
        assert dt_node_status_okay(OVERLAY, "&spi1")
        assert not dt_node_status_okay(OVERLAY, "&spi0")


class TestDtIterNodes:
    def test_nodes(self) -> None:
        from embedeval.check_utils import dt_iter_nodes

        nodes = {name: (label, own) for label, name, own in dt_iter_nodes(OVERLAY)}
        assert nodes["flash@0"][0] == "ext_flash"
        assert "jedec,spi-nor" in nodes["flash@0"][1]
        assert nodes["&spi1"][0] is None
        assert "jedec" not in nodes["&spi1"][1]
        assert "ctrl-gpios" in nodes["zephyr,user"][1]
        assert "/" in nodes


class TestGpioFlags:
    @pytest.mark.parametrize(
        ("flags", "low"),
        [
            ("GPIO_ACTIVE_LOW", True),
            ("GPIO_ACTIVE_HIGH", False),
            ("(GPIO_ACTIVE_LOW | GPIO_PULL_UP)", True),
            ("0", False),
            ("1", True),
            ("0x11", True),
            ("&gpio0", None),
        ],
    )
    def test_polarity(self, flags: str, low: bool | None) -> None:
        from embedeval.check_utils import dt_gpio_active_low

        assert dt_gpio_active_low(flags) is low
