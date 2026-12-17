"""Intent classifier. TF-IDF + Logistic Regression trained on seed queries."""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from preprocess import preprocess_str
SEED = {
    "greeting": [
        "hello", "hi", "hi there", "hey", "good morning", "good afternoon",
        "assalamualaikum", "salam",
    ],
    "thanks": [
        "thanks", "thank you", "thank you so much", "bye", "goodbye",
        "ok thanks", "got it thank you", "see you",
    ],
    "contact": [
        "how can i contact the admin", "what is the admin email", "admissions office phone number",
        "university website link", "official website url", "helpline number",
        "where can i email for help", "contact information of university",
        "office hours and email address", "who do i contact for admission queries",
    ],
    "eligibility": [
        "can i get admission with 72% in ics", "am i eligible for bscs",
        "i have 80 percent in pre engineering can i apply",
        "do i qualify for bba with 65% marks", "check my eligibility",
        "my intermediate marks are 70% will i be selected",
        "eligible for software engineering with fa",
        "i got 85% in matric and 75% in fsc can i apply",
        "what is the eligibility criteria for bscs",
        "minimum percentage required for bba",
    ],
    "fee": [
        "what is the fee for bscs", "how much is the tuition fee",
        "fee structure of bba", "what are the admission charges",
        "how much do i have to pay per semester", "hostel and security fee",
        "is there any scholarship or fee discount", "semester fee details",
    ],
    "deadline": [
        "when is the last date to apply", "admission deadline",
        "what is the closing date for applications", "when do admissions open",
        "last date of fee submission", "when does the application form close",
        "application schedule and dates",
    ],
    "courses": [
        "what courses are taught in semester 1", "list of subjects in bscs",
        "course outline of software engineering", "how many credit hours is data structures",
        "which subjects are in the first semester", "syllabus and curriculum",
    ],
    "timetable": [
        "what is the timetable for bscs", "when is dr ali available",
        "professor office hours and availability", "monday class schedule",
        "which room is my lecture in", "show section timetable",
    ],
    "learning": [
        "explain normalization in database", "what is polymorphism in oop",
        "notes on operating systems", "summarize lecture 3",
        "help me learn data structures", "define binary search tree",
    ],
    "general": [
        "what is the attendance policy", "tell me about the university",
        "what is the grading system", "are there transport facilities",
        "where is the campus located", "what is the admission procedure",
        "what documents are required for admission", "rules for exams",
        "hostel facilities for students", "library timings and rules",
    ],
}


class IntentClassifier:
    def __init__(self):
        X, y = [], []
        for label, qs in SEED.items():
            for q in qs:
                X.append(preprocess_str(q))
                y.append(label)
        self.vec = TfidfVectorizer(ngram_range=(1, 2))
        self.clf = LogisticRegression(max_iter=1000, C=10).fit(self.vec.fit_transform(X), y)

    def predict(self, text: str):
        p = self.clf.predict_proba(self.vec.transform([preprocess_str(text)]))[0]
        i = p.argmax()
        return self.clf.classes_[i], float(p[i])
