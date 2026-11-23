# AI for My Research: Build Something You Would Actually Use

## 1. Background and Objective

Large language models (LLMs) are rapidly changing how researchers read papers, develop ideas, write code, design experiments, and analyze results. Beyond using AI as a general-purpose chatbot, researchers can now build personalized AI-powered tools that support specific aspects of their own research workflows.

Projects such as Andrej Karpathy’s LLM Wiki and Autoresearch illustrate how LLMs can be integrated into systems for organizing knowledge, exploring ideas, conducting experiments, and supporting research activities.

In this assignment, you will **design and implement a small, functional, LLM-powered program that supports your own academic research**.

The goal is not to build the most sophisticated AI system, but to create something that you would **genuinely want to use in your research, even after this course ends**.

You are strongly encouraged to be creative and explore how AI can improve your research productivity, help you identify new research opportunities, or enable research activities that would otherwise be difficult or time-consuming.

## 2. Possible Project Ideas

The following examples illustrate possible directions. **You are not limited to these ideas**, and original ideas tailored to your own research are strongly encouraged.

- **Research Meeting Copilot**: Analyze past research meetings, identify unresolved issues, predict questions your advisor may ask, and suggest preparation steps for upcoming meetings.
- **Research Gap Finder**: Analyze research papers, compare existing approaches and their limitations, and identify potentially unexplored problems or new research opportunities.
- **AI Research Reviewer**: Critically evaluate research ideas, mathematical arguments, algorithm designs, experimental methodologies, or draft manuscripts, and provide constructive feedback.
- **Autonomous Research Assistant**: Analyze experimental results, suggest follow-up experiments, explore alternative configurations, or automatically execute experiments within a defined workflow.
- **Personal Research Wiki**: Organize research papers, notes, ideas, and experimental findings into a continuously evolving knowledge base that supports meaningful retrieval and reasoning.
- **Interdisciplinary Research Explorer**: Identify connections between different research fields, discover potentially transferable techniques, and suggest interdisciplinary research directions.

These are only examples. Your project may address **any meaningful aspect of your own research**, including literature exploration, problem formulation, theoretical analysis, algorithm development, experimentation, or research management.

## 3. Project Requirements

### R1. Research Relevance

Identify a specific problem, limitation, or opportunity in your own research workflow. Explain why this problem matters and how your program could help address it. Your project should be motivated by a genuine research need rather than simply demonstrating an available AI technology.

### R2. LLM at the Core

An LLM must play an essential role in your program.

Merely using an LLM to generate code, build a user interface, or perform a trivial task is not sufficient.

Your program should meaningfully leverage LLM capabilities such as reasoning, synthesis, planning, analysis, knowledge integration, or decision support.

A useful question to consider is:

_If the LLM were removed, would the core functionality of my program still be possible?_

You may use commercial LLM APIs, open-source models, retrieval-augmented generation (RAG), tool calling, agent frameworks, or other relevant technologies.

No particular model, framework, or architecture is required.

### R3. Working Prototype

Implement a **functional program** that demonstrates your proposed idea.

A simple command-line tool, Python script, web application, or other executable program is acceptable.

You are not required to build a polished interface, train a new model, or develop a complex multi-agent system.
The emphasis is on meaningful functionality rather than technical complexity.

### R4. Added Value Beyond a General Chatbot

Explain what makes your program useful beyond simply asking ChatGPT, Claude, or another general-purpose LLM the same question.

For example, your system might integrate personal research materials, maintain context across interactions, automate repeated tasks, combine multiple sources of evidence, or execute a structured research workflow.

You do not need to outperform general-purpose LLMs on every task, but your program should provide **identifiable added value**.

### R5. Long-Term Usefulness

Design your program with the goal of making it useful **beyond this assignment**.

Ideally, it should address a recurring research need or support a research activity that you expect to perform in the future.

A small but genuinely useful tool is preferable to an elaborate system that has little practical value.

### R6. Demonstration and Critical Evaluation

Demonstrate your program using at least one **realistic example related to your research**.

Explain what the program does, what results it produces, and whether those results are useful.

Also discuss its limitations, including incorrect outputs, unreliable reasoning, practical constraints, or situations in which the program does not work as expected.

You are not expected to develop a publishable research contribution or achieve state-of-the-art performance.

You are encouraged to compare your program with directly using a general-purpose LLM for the same task, and explain what additional benefits your program provides.

## 4. Technical Report

Submit a short technical report addressing the following questions.

### Q1. Motivation and Research Need

What research problem or workflow does your program address? Why did you choose this problem, and how does it relate to your own research?

### Q2. System Design and LLM Integration

How does your program work?

Describe its main components, inputs, outputs, and the role of the LLM.

Explain why an LLM is necessary and what distinguishes your program from direct interaction with a general-purpose chatbot.

### Q3. Demonstration and Usefulness

Provide concrete examples demonstrating your program.

What tasks can it perform, and how useful are its outputs for your actual research?

Include representative inputs and outputs, and explain how you evaluated their usefulness.

Do not merely describe what your program is intended to do. Demonstrate what it actually does, and critically assess the quality and usefulness of its outputs.

### Q4. Limitations and Future Use

What are the limitations of your current implementation?

What would you improve if you continued developing it?

Most importantly, **would you actually continue using this program in your research after this course? Why or why not?**

## 5. General Guidelines

- **Scope**: Build a small but functional research-oriented AI tool. Large-scale systems and technically sophisticated architectures are not required.
- **Creativity**: You are encouraged to propose your own ideas. The project does not need to follow the examples provided in this assignment.
- **LLM and AI Tools**: You are free to use ChatGPT, Claude, Gemini, open-source LLMs, AI coding assistants, and existing AI development frameworks.
- **Implementation**: Any reasonable programming language, framework, or development environment is acceptable.
- **Report Length**: Approximately 3–5 pages, excluding references. Focus on clarity and substance rather than length.
- **Language**: The technical report must be written in **English**. The demonstration video may be presented in **either Korean or English**.
- **Reproducibility**: Provide sufficient instructions and sample inputs for others to understand and, where practical, run your program.
- **Academic Integrity**: Clearly acknowledge external tools, libraries, models, and resources used. Do not misrepresent LLM-generated outputs as independently verified results.
- **Research Data and Privacy**: Do not disclose confidential research materials, unpublished results, private meeting records, or personal information without appropriate authorization. Anonymized or synthetic examples may be used when necessary.

## 6. Evaluation Criteria

| Criteria | Weight |
| --- | ---: |
| Research problem identification and motivation | 20% |
| Creativity and meaningful integration of LLMs | 25% |
| Functionality and implementation quality | 20% |
| Practical usefulness and demonstration | 25% |
| Critical evaluation and reflection | 10% |
| **Total** | **100%** |

**Important**: Projects will not be evaluated primarily on the complexity of their architecture, the number of AI agents, or the sophistication of their user interface.

A simple program that provides meaningful research benefits may receive a higher evaluation than a complex system with limited practical usefulness.

## 7. Submission

Submit a single ZIP file containing the following materials:
1. **Technical Report (PDF)**: Submit a short report (approximately 3–5 pages) following the questions in Section 4. The report must be written in English. Include the URL of your GitHub repository in the report.
2. **Demonstration Video (MP4)**: Submit a 3–5 minute video demonstrating your program. The video should show the program actually running, explain its main features, and demonstrate at least one realistic research-related use case. The video may be recorded in Korean or English.
3. **GitHub Repository**: Upload your source code to a GitHub repository. The repository must include a README.md file describing the project’s purpose, main features, installation instructions, and usage examples. The repository URL must be included in your technical report. A public repository is expected. If you need to use a private repository, contact the instructor individually in advance to arrange access. Do not upload API keys, passwords, confidential research data, or other sensitive information.

**Submission Format**: Compress the technical report (PDF) and demonstration video (MP4) into a single ZIP file. You do not need to include your source code in the ZIP file, as it will be submitted through GitHub.

The filenames should include your **student ID and name**, for example:

- Assignment2 20250000 Gildong Hong.zip
- Assignment2 20250000 Gildong Hong.pdf
- Assignment2 20250000 Gildong Hong.mp4

Make sure your implementation and documentation are sufficiently clear for the instructor to understand and evaluate your program.

<div align="center">

**Don’t build something just for this assignment.**

**Build something you would actually use in your research.**

</div>


