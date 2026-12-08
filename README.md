# Entity Shader Language

## Purpose
This language aims to support modding features for games using Entity-Component-Systems by providing a C-like entity shading language

## Target Users
Game developers, game modders. Expected to be proficient in the procedural inner workings of a C-like language.

## Design Principles
1. Data-Driven
2. Sandboxed & Type Safe
4. Robust familiarity with C features

## Initial Features
1. C Structures supported out of the box
2. Decorator "@entry" tells the compiler that:
  a. a function should be a registered system
  b. it serves as one (of many) entry points into execution 
4. "const" and "mut" keywords tell the compiler to enforce certain access patterns and hint the interpretter as to what order systems are to be executed
5. References are the type-safe boundary between bytecode and the interpretter. They *always* point to a valid instance!
6. Functions return by value to prevent RCEs




```
Because of the fact that this project is meant to be simultaneusly a great part of my resume, as well as extremely modular for future development,
the layout of this project is not exactly contingent with the shape of the assigned project, and the compilation process is not exactly
straightforward. I wanted to be able to expand the language in the future (hence a lot of shared code and files that do more than originally assigned)

As of right now, the ESL Runtime is a standalone object file containing main() and the standard library. This is linked with the object created by the ESL compiler,
producing the final executable


