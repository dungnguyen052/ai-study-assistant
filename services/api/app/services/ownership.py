from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Conversation, Course, Document, Flashcard, FlashcardDeck, Note, Quiz, QuizQuestion, User


def own_course(db: Session, user: User, course_id: str) -> Course:
    course = db.scalar(select(Course).where(Course.id == course_id, Course.owner_id == user.id))
    if not course:
        raise HTTPException(status_code=404, detail='Không tìm thấy môn học')
    return course


def own_note(db: Session, user: User, note_id: str) -> Note:
    note = db.scalar(select(Note).where(Note.id == note_id, Note.owner_id == user.id))
    if not note:
        raise HTTPException(status_code=404, detail='Không tìm thấy ghi chú')
    return note


def own_document(db: Session, user: User, document_id: str) -> Document:
    document = db.scalar(select(Document).where(Document.id == document_id, Document.owner_id == user.id))
    if not document:
        raise HTTPException(status_code=404, detail='Không tìm thấy tài liệu')
    return document


def own_conversation(db: Session, user: User, conversation_id: str) -> Conversation:
    conversation = db.scalar(select(Conversation).where(Conversation.id == conversation_id, Conversation.owner_id == user.id))
    if not conversation:
        raise HTTPException(status_code=404, detail='Không tìm thấy cuộc trò chuyện')
    return conversation


def own_quiz(db: Session, user: User, quiz_id: str) -> Quiz:
    quiz = db.scalar(select(Quiz).where(Quiz.id == quiz_id, Quiz.owner_id == user.id))
    if not quiz:
        raise HTTPException(status_code=404, detail='Không tìm thấy quiz')
    return quiz


def own_quiz_question(db: Session, user: User, quiz_id: str, question_id: str) -> QuizQuestion:
    own_quiz(db, user, quiz_id)
    question = db.scalar(select(QuizQuestion).where(QuizQuestion.id == question_id, QuizQuestion.quiz_id == quiz_id))
    if not question:
        raise HTTPException(status_code=404, detail='Không tìm thấy câu hỏi')
    return question


def own_flashcard_deck(db: Session, user: User, deck_id: str) -> FlashcardDeck:
    deck = db.scalar(select(FlashcardDeck).where(FlashcardDeck.id == deck_id, FlashcardDeck.owner_id == user.id))
    if not deck:
        raise HTTPException(status_code=404, detail='Không tìm thấy bộ flashcard')
    return deck


def own_flashcard(db: Session, user: User, deck_id: str, card_id: str) -> Flashcard:
    own_flashcard_deck(db, user, deck_id)
    card = db.scalar(select(Flashcard).where(Flashcard.id == card_id, Flashcard.deck_id == deck_id))
    if not card:
        raise HTTPException(status_code=404, detail='Không tìm thấy flashcard')
    return card
