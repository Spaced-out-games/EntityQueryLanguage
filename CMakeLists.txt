cmake_minimum_required(VERSION 3.20)
project(ESLRuntime LANGUAGES C)

add_library(esl_runtime SHARED esl_native.c)
