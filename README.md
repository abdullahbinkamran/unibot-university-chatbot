# UniBot — University Admission & Student Assistant (BIIT)

A role-based university chatbot and knowledge-management web app built with **FastAPI**, **Microsoft SQL Server** (pyodbc) and a lightweight HTML/CSS/JavaScript frontend.

It helps prospective students learn about programs, admissions, fees and eligibility, while enrolled students study from admin-uploaded course materials and check teacher timetables.

## Features by role

**Guest (no login)**
- Ask about programs, admission procedures, fee structures, deadlines and admin contact details
- Check admission eligibility through a guided multi-turn Q&A flow
- No access to student-only study materials or teacher timetables

**Student (ARID-No + password)**
- Course outlines, lecture notes and study materials uploaded by the admin
- Teacher timetables and professor availability
- Saved chat history, with deletion of individual sessions

**Admin (email + password)**
- Upload, simplify and index PDF/text documents into the knowledge base
- Add, edit and delete programs and admission criteria (name, duration, academic year, minimum %, minimum test score)
- Create student accounts, activate/deactivate them, reset passwords
- Manage university contact settings and view user feedback ratings

## NLP and system concepts

| Concept | File | What it does |
|---|---|---|
| Text preprocessing | `preprocess.py` | Lowercasing, punctuation/whitespace normalization, tokenization |
| Chunking + TF-IDF search | `knowledge_base.py` | Splits documents into chunks, ranks them with TF-IDF and cosine similarity |
| Intent classification | `intent.py` | greeting, thanks, eligibility, criteria_info, fee, deadline, courses, contact, timetable, general |
| Entity extraction + query expansion | `extractors.py` | Program names, study groups, percentages, test scores, semesters; domain synonyms |
| Multi-turn slot filling | `bot.py`, `eligibility.py` | Per-session state (`ChatState`) for follow-up questions in eligibility and timetable queries |

## Project structure

```
app.py             FastAPI backend: auth, chat and admin endpoints
bot.py             Chatbot routing, role access and responses
repo.py            SQL Server queries (pyodbc)
db.py              Database connection and .env loader
auth.py            Password hashing and JWT authentication
knowledge_base.py  Document chunking and TF-IDF cosine search
intent.py          Intent classifier
extractors.py      Entity extraction and query expansion
eligibility.py     Multi-turn admission eligibility logic
preprocess.py      Text cleaning and tokenization
static/index.html  Single-page web UI
start.bat          Windows launcher
requirements.txt   Python dependencies
```

## Setup

1. Install dependencies
   ```bash
   pip install -r requirements.txt
   ```
2. Create a `.env` file in the project root (never commit it)
   ```
   DB_SERVER=localhost
   DB_NAME=University_Bot
   DB_TRUSTED=yes
   DB_DRIVER=ODBC Driver 17 for SQL Server
   JWT_SECRET=your-long-random-secret
   ```
   For SQL Server Authentication, set `DB_TRUSTED=no` and add `DB_USER` and `DB_PASSWORD`.
3. Verify the database connection
   ```bash
   python test_db.py
   ```
4. Create the first admin account
   ```bash
   python create_admin.py
   ```
5. Start the server with `start.bat`, or
   ```bash
   python -m uvicorn app:app
   ```
   then open http://127.0.0.1:8000/

## Tech stack

Python · FastAPI · Microsoft SQL Server · pyodbc · JWT · TF-IDF / cosine similarity · HTML/CSS/JavaScript


## Authors

Built by [Abdullah Bin Kamran](https://github.com/abdullahbinkamran) and [Ahmad Mustafa Kiani](https://www.linkedin.com/in/ahmad-mustafa-kiani-8428bb38a/).
