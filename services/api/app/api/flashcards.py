from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import current_user
from app.models import Flashcard, FlashcardDeck, FlashcardLearningState, User
from app.schemas.contracts import (
    FlashcardCreate, FlashcardDeckCreate, FlashcardDeckDetail, FlashcardDeckRead,
    FlashcardDeckUpdate, FlashcardRead, FlashcardStateUpdate, FlashcardUpdate,
)
from app.services.ownership import own_course, own_flashcard, own_flashcard_deck

router = APIRouter()


def card_read(card: Flashcard, state: FlashcardLearningState | None) -> dict:
    return {
        'id': card.id, 'front': card.front, 'back': card.back, 'position': card.position,
        'remembered': state.remembered if state else False,
        'reviewed_at': state.reviewed_at if state else None,
    }


def deck_read(db: Session, user: User, deck: FlashcardDeck, include_cards: bool = False) -> dict:
    cards = db.scalars(select(Flashcard).where(Flashcard.deck_id == deck.id).order_by(Flashcard.position)).all()
    states = db.scalars(
        select(FlashcardLearningState).where(
            FlashcardLearningState.owner_id == user.id,
            FlashcardLearningState.card_id.in_([card.id for card in cards]) if cards else False,
        )
    ).all() if cards else []
    state_by_card = {state.card_id: state for state in states}
    result = {
        'id': deck.id, 'title': deck.title, 'description': deck.description, 'course_id': deck.course_id,
        'source_type': deck.source_type, 'card_count': len(cards),
        'remembered_count': sum(bool(state_by_card.get(card.id) and state_by_card[card.id].remembered) for card in cards),
        'created_at': deck.created_at, 'updated_at': deck.updated_at,
    }
    if include_cards:
        result['cards'] = [card_read(card, state_by_card.get(card.id)) for card in cards]
    return result


@router.get('/flashcard-decks', response_model=list[FlashcardDeckRead], tags=['flashcards'])
def list_decks(course_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(FlashcardDeck).where(FlashcardDeck.owner_id == user.id)
    if course_id is not None:
        own_course(db, user, course_id)
        query = query.where(FlashcardDeck.course_id == course_id)
    decks = db.scalars(query.order_by(FlashcardDeck.updated_at.desc())).all()
    return [deck_read(db, user, deck) for deck in decks]


@router.post('/flashcard-decks', response_model=FlashcardDeckRead, status_code=201, tags=['flashcards'])
def create_deck(data: FlashcardDeckCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if data.course_id:
        own_course(db, user, data.course_id)
    deck = FlashcardDeck(owner_id=user.id, **data.model_dump())
    db.add(deck)
    db.commit()
    db.refresh(deck)
    return deck_read(db, user, deck)


@router.get('/flashcard-decks/{deck_id}', response_model=FlashcardDeckDetail, tags=['flashcards'])
def get_deck(deck_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return deck_read(db, user, own_flashcard_deck(db, user, deck_id), include_cards=True)


@router.patch('/flashcard-decks/{deck_id}', response_model=FlashcardDeckRead, tags=['flashcards'])
def update_deck(deck_id: str, data: FlashcardDeckUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    deck = own_flashcard_deck(db, user, deck_id)
    updates = data.model_dump(exclude_unset=True)
    if updates.get('course_id') is not None:
        own_course(db, user, updates['course_id'])
    for key, value in updates.items():
        setattr(deck, key, value)
    db.commit()
    db.refresh(deck)
    return deck_read(db, user, deck)


@router.delete('/flashcard-decks/{deck_id}', status_code=204, tags=['flashcards'])
def delete_deck(deck_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own_flashcard_deck(db, user, deck_id))
    db.commit()


@router.post('/flashcard-decks/{deck_id}/cards', response_model=FlashcardRead, status_code=201, tags=['flashcards'])
def create_card(deck_id: str, data: FlashcardCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    own_flashcard_deck(db, user, deck_id)
    position = db.scalar(select(func.count()).select_from(Flashcard).where(Flashcard.deck_id == deck_id)) or 0
    card = Flashcard(deck_id=deck_id, position=position, **data.model_dump())
    db.add(card)
    db.commit()
    db.refresh(card)
    return card_read(card, None)


@router.patch('/flashcard-decks/{deck_id}/cards/{card_id}', response_model=FlashcardRead, tags=['flashcards'])
def update_card(deck_id: str, card_id: str, data: FlashcardUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    card = own_flashcard(db, user, deck_id, card_id)
    card.front = data.front
    card.back = data.back
    db.commit()
    db.refresh(card)
    state = db.scalar(select(FlashcardLearningState).where(FlashcardLearningState.owner_id == user.id, FlashcardLearningState.card_id == card.id))
    return card_read(card, state)


@router.delete('/flashcard-decks/{deck_id}/cards/{card_id}', status_code=204, tags=['flashcards'])
def delete_card(deck_id: str, card_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    card = own_flashcard(db, user, deck_id, card_id)
    deleted_position = card.position
    db.delete(card)
    db.flush()
    remaining = db.scalars(
        select(Flashcard).where(Flashcard.deck_id == deck_id, Flashcard.position > deleted_position).order_by(Flashcard.position)
    ).all()
    for item in remaining:
        item.position -= 1
    db.commit()


@router.put('/flashcard-decks/{deck_id}/cards/{card_id}/state', response_model=FlashcardRead, tags=['flashcards'])
def set_card_state(deck_id: str, card_id: str, data: FlashcardStateUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    card = own_flashcard(db, user, deck_id, card_id)
    state = db.scalar(select(FlashcardLearningState).where(FlashcardLearningState.owner_id == user.id, FlashcardLearningState.card_id == card.id))
    if state:
        state.remembered = data.remembered
    else:
        state = FlashcardLearningState(owner_id=user.id, card_id=card.id, remembered=data.remembered)
        db.add(state)
    db.commit()
    db.refresh(state)
    return card_read(card, state)
