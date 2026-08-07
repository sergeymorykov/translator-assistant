# AI Meeting Interpreter

## Goal

Desktop application that helps a Russian-speaking student communicate with an English-speaking person during online meetings.

The application performs real-time speech recognition, translation and speech synthesis.

Target meeting platform:
- Yandex Telemost

Primary language:
- Russian

Target language:
- English

Target user:
- Computer Science student.

The application must prioritize:
- low latency
- natural communication
- reliability
- modular architecture

## Primary Goal

The application is **not** a machine translator.

It is a real-time meeting assistant for a Russian-speaking Computer Science student communicating with an English-speaking person.

The assistant has two equally important responsibilities:

1. Help the user understand the remote participant by showing a Russian translation of English speech.

2. Help the user speak English by:
   - translating Russian speech into natural academic English,
   - displaying the English sentence,
   - synthesizing high-quality English speech,
   - playing it only in the user's headphones,
   - allowing the user to repeat it aloud.

The synthesized English speech is intended for the user only and is never automatically transmitted to the meeting.