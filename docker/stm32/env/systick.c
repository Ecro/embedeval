/* SysTick handler supplied by the build environment (CubeMX generates it
 * in stm32f4xx_it.c). Linked only when the answer does not define its own. */
#include "stm32f4xx_hal.h"
#ifdef EMBEDEVAL_FREERTOS
#include "FreeRTOS.h"
#include "task.h"
extern void xPortSysTickHandler(void);
#endif

void SysTick_Handler(void)
{
	HAL_IncTick();
#ifdef EMBEDEVAL_FREERTOS
	if (xTaskGetSchedulerState() != taskSCHEDULER_NOT_STARTED) {
		xPortSysTickHandler();
	}
#endif
}
