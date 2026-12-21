#pragma once
#include <pthread.h>
#include <semaphore.h>
#include <unistd.h>
#include <cstdint>
typedef void *TaskHandle_t;
typedef sem_t *SemaphoreHandle_t;
typedef int BaseType_t;
typedef unsigned TickType_t;
#define pdPASS 1
#define pdTRUE 1
#define pdMS_TO_TICKS(x) (x)
