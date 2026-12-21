#pragma once
#include "FreeRTOS.h"
static inline void vTaskDelay(unsigned ms) { usleep(ms * 1000); }
static inline int xTaskCreate(void (*fn)(void *), const char *, unsigned, void *arg, int, TaskHandle_t *h) {
  pthread_t *t = new pthread_t;
  struct A { void (*fn)(void *); void *arg; };
  A *a = new A{fn, arg};
  pthread_create(t, nullptr, [](void *p) -> void * { A *a = (A *) p; a->fn(a->arg); return nullptr; }, a);
  pthread_detach(*t);
  if (h) *h = t;
  return 1;
}
static inline void vTaskDelete(void *) { pthread_exit(nullptr); }
static inline unsigned uxTaskGetStackHighWaterMark(void *) { return 0; }
