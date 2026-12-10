"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "range_check_sum_wraps",
        "description": "range checked as OFFSET + COUNT <= 512 in 32 bits: an offset near "
        "2^32 wraps around and passes",
        "mutation": lambda code: code.replace(
            "return off <= PARAM_AREA_SIZE && cnt <= PARAM_AREA_SIZE - off;",
            "return off + cnt <= PARAM_AREA_SIZE;",
        ),
    },
    {
        "name": "write_count_trusted",
        "description": "WRITE copies COUNT bytes without checking they came with the "
        "request (over-read of the datagram)",
        "mutation": lambda code: code.replace(
            "\tif (req_len - WRITE_HDR_LEN != (size_t)cnt) {\n\t\treturn ST_BAD_LENGTH;\n\t}\n",
            "",
        ),
    },
    {
        "name": "response_size_unchecked",
        "description": "READ data written without checking resp_cap",
        "mutation": lambda code: code.replace(
            "\tif ((size_t)cnt > resp_cap - RESP_HDR_LEN) {\n\t\treturn ST_TOO_BIG;\n\t}\n", ""
        ),
    },
    {
        "name": "copy_forward_byte_loop",
        "description": "COPY with a forward byte loop: overlapping ranges with DST after SRC "
        "are smeared",
        "mutation": lambda code: code.replace(
            "\tmemmove(param_area() + dst, param_area() + src, cnt);",
            "\tfor (uint16_t i = 0; i < cnt; i++) {\n"
            "\t\tparam_area()[dst + i] = param_area()[src + i];\n\t}",
        ),
    },
    {
        "name": "read_length_unchecked",
        "description": "READ parses OFFSET/COUNT without checking the request length",
        "mutation": lambda code: code.replace(
            "\tif (req_len != READ_LEN) {\n\t\treturn ST_BAD_LENGTH;\n\t}\n", ""
        ),
    },
]
