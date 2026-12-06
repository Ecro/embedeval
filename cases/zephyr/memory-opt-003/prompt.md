Write a Zephyr RTOS application that demonstrates two different dynamic memory allocation strategies: one for variable-size allocations and one for fixed-size allocations.

Requirements:
1. Include zephyr/kernel.h and string.h
2. Set up both a variable-size allocator (total pool: 1024 bytes) and a fixed-size block allocator (block size: 32 bytes, 8 blocks, 4-byte alignment)
3. Variable-size demo:
   - Allocate 100 bytes (non-blocking)
   - Check for allocation failure
   - Write data to the buffer and print the pointer
   - Free the allocation
4. Fixed-size demo:
   - Allocate one block (non-blocking)
   - Check for allocation failure
   - Write data to the block and print how many blocks are in use
   - Free the block
5. Print a message explaining why each allocator was chosen for its use case

Console output contract (checked when the firmware runs): on a successful run the console output must contain each of these strings verbatim (case-sensitive), printed with printk or printf:
- `Slab freed, used=`
- `Slab demo: allocating 32-byte block (fixed size -> use slab)`
- `Heap demo: allocating 100 bytes (variable size -> use heap)`

Output ONLY the complete C source file.
