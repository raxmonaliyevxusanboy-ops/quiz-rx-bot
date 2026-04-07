import logging
import random
import pandas as pd
import os
import asyncio
import json
import firebase_admin
from firebase_admin import credentials, db
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.types import (Message, ReplyKeyboardMarkup, KeyboardButton,
                           CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, PollAnswer)
from dotenv import load_dotenv

# .env faylini yuklash
load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")
BOT_USERNAME = os.getenv("BOT_USERNAME")
ADMIN_ID = int(os.getenv("ADMIN_ID", 0))

# --- FIREBASE NI SOZLASH ---
# noinspection PyProtectedMember
if not firebase_admin._apps:
    try:
        fb_creds = os.getenv("FIREBASE_CREDENTIALS")
        if fb_creds:
            cred = credentials.Certificate(json.loads(fb_creds))
        else:
            cred = credentials.Certificate("service_account.json")

        firebase_admin.initialize_app(cred, {
            'databaseURL': DATABASE_URL
        })
        print("✅ Firebase muvaffaqiyatli ulandi!")
    except Exception as err:
        print(f"❌ Firebase xatosi: {err}")

# --- BOT OBYEKTLARI (ENG CHEPGA SURILGAN) ---
logging.basicConfig(level=logging.INFO)
bot = Bot(token=TOKEN)
dp = Dispatcher()


# --- FSM HOLATLARI ---
class UserReg(StatesGroup):
    waiting_for_name = State()


class QuizStates(StatesGroup):
    in_progress = State()
    waiting_for_continue = State()


class ExcelUpload(StatesGroup):
    waiting_for_file = State()
    waiting_for_name = State()
    waiting_for_time = State()


class ManualCreate(StatesGroup):
    waiting_for_topic_name = State()
    waiting_for_question = State()
    waiting_for_correct = State()
    waiting_for_wrong1 = State()
    waiting_for_wrong2 = State()
    waiting_for_wrong3 = State()
    waiting_for_time = State()


# --- KLAVIATURALAR ---
def get_main_menu():
    kb = [
        [KeyboardButton(text="📊 Testni boshlash")],
        [KeyboardButton(text="🏆 Reyting"), KeyboardButton(text="👤 Profil")],
        [KeyboardButton(text="✍️ Test yaratish (Qo'lda)"), KeyboardButton(text="📥 Excel yuklash")]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)


def get_back_kb():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="⬅️ Ortga")]], resize_keyboard=True)


def get_cancel_kb():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🏁 Testni yakunlash")], [KeyboardButton(text="⬅️ Ortga")]],
        resize_keyboard=True
    )


# --- REYTING HANDLERI ---
@dp.message(F.text == "🏆 Reyting")
async def show_rating(message: Message, state: FSMContext):
    await state.clear()
    users_ref: dict = db.reference('users').get() or {}
    if not users_ref:
        await message.answer("Hozircha reyting mavjud emas.")
        return

    users_list = []
    for uid, data in users_ref.items():
        if isinstance(data, dict):
            users_list.append({
                'name': data.get('name', 'Noma\'lum'),
                'score': data.get('total_score', 0)
            })

    users_list = sorted(users_list, key=lambda x: x['score'], reverse=True)[:10]
    text = "🏆 <b>TOP 10 Reyting:</b>\n\n"
    for i, user in enumerate(users_list, 1):
        text += f"{i}. {user['name']} — {user['score']} ball\n"
    await message.answer(text, parse_mode="HTML")


# --- ASOSIY KOMANDALAR ---
@dp.message(Command("start"))
@dp.message(F.text == "⬅️ Ortga")
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    user_id = str(message.from_user.id)
    user_ref = db.reference(f'users/{user_id}')
    u_data: dict = user_ref.get() or {}

    all_users = db.reference('users').get() or {}
    user_count = len(all_users)

    if not u_data:
        await state.set_state(UserReg.waiting_for_name)
        await message.answer(
            f"Xush kelibsiz! Botimizda <b>{user_count}</b> ta foydalanuvchi bor.\n\nIsmingizni kiriting:",
            parse_mode="HTML")
        return

    args = message.text.split()
    if len(args) > 1 and args[1].startswith("topic_"):
        topic = args[1].replace("topic_", "")
        sets: dict = db.reference(f'settings/{topic}').get() or {}
        await state.update_data(
            topic=topic, score=0, current_idx=0,
            time=sets.get('time', 10), mode="global", missed_count=0
        )
        await state.set_state(QuizStates.in_progress)
        await message.answer(f"🚀 {topic} testi boshlanmoqda...")
        await quiz_engine(message.from_user.id, state)
        return

    name = u_data.get('name', 'Foydalanuvchi')
    await message.answer(
        f"Xush kelibsiz, {name}!\nBot foydalanuvchilari soni: <b>{user_count}</b> ta.",
        reply_markup=get_main_menu(),
        parse_mode="HTML"
    )


@dp.message(UserReg.waiting_for_name)
async def register_user(message: Message, state: FSMContext):
    name = message.text.strip()
    db.reference(f'users/{message.from_user.id}').set({
        'name': name,
        'username': message.from_user.username,
        'total_score': 0
    })
    await state.clear()
    await message.answer(f"Rahmat, {name}! Endi testlarni boshlashingiz mumkin.", reply_markup=get_main_menu())


@dp.message(lambda message: message.text and "Profil" in message.text)
async def show_profile(message: Message, state: FSMContext):
    await state.clear()
    user_id = str(message.from_user.id)
    user_data: dict = db.reference(f'users/{user_id}').get() or {}

    if user_data:
        text = (
            f"👤 <b>Profilingiz:</b>\n"
            f"🆔 ID: <code>{user_id}</code>\n"
            f"📝 Ism: {user_data.get('name')}\n"
            f"🏆 Ball: {user_data.get('total_score', 0)}"
        )
        await message.answer(text, parse_mode="HTML", reply_markup=get_main_menu())
    else:
        await message.answer("Profil topilmadi. /start bosing.")


# --- QO'LDA TEST YARATISH ---
@dp.message(F.text == "✍️ Test yaratish (Qo'lda)")
async def manual_start(message: Message, state: FSMContext):
    await state.set_state(ManualCreate.waiting_for_topic_name)
    await message.answer("📝 Yangi test mavzusi nomini yozing:", reply_markup=get_back_kb())


@dp.message(ManualCreate.waiting_for_topic_name)
async def manual_topic(message: Message, state: FSMContext):
    if message.text == "⬅️ Ortga": return
    await state.update_data(topic_name=message.text.strip().replace(".", "_"))
    await state.set_state(ManualCreate.waiting_for_question)
    await message.answer("❓ Savolni yozing:", reply_markup=get_cancel_kb())


@dp.message(ManualCreate.waiting_for_question)
async def manual_ques(message: Message, state: FSMContext):
    if message.text == "🏁 Testni yakunlash":
        await state.set_state(ManualCreate.waiting_for_time)
        await message.answer("⏱ Vaqt (sekundda):", reply_markup=get_back_kb())
        return
    await state.update_data(current_q=message.text)
    await state.set_state(ManualCreate.waiting_for_correct)
    await message.answer("✅ TO'G'RI javob:")


@dp.message(ManualCreate.waiting_for_correct)
async def manual_correct(message: Message, state: FSMContext):
    await state.update_data(correct=message.text)
    await state.set_state(ManualCreate.waiting_for_wrong1)
    await message.answer("❌ 1-NOTO'G'RI javob:")


@dp.message(ManualCreate.waiting_for_wrong1)
async def manual_w1(message: Message, state: FSMContext):
    await state.update_data(w1=message.text)
    await state.set_state(ManualCreate.waiting_for_wrong2)
    await message.answer("❌ 2-NOTO'G'RI javob:")


@dp.message(ManualCreate.waiting_for_wrong2)
async def manual_w2(message: Message, state: FSMContext):
    await state.update_data(w2=message.text)
    await state.set_state(ManualCreate.waiting_for_wrong3)
    await message.answer("❌ 3-NOTO'G'RI javob:")


@dp.message(ManualCreate.waiting_for_wrong3)
async def manual_w3(message: Message, state: FSMContext):
    data = await state.get_data()
    topic = data['topic_name']
    path = f'topics/{topic}' if message.from_user.id == ADMIN_ID else f'user_topics/{message.from_user.id}/{topic}'
    db.reference(path).push({
        'q': data['current_q'],
        'correct': data['correct'],
        'wrong': [data['w1'], data['w2'], message.text]
    })
    await state.set_state(ManualCreate.waiting_for_question)
    await message.answer("✨ Saqlandi! Keyingi savol yoki '🏁 Testni yakunlash':", reply_markup=get_cancel_kb())


@dp.message(ManualCreate.waiting_for_time)
async def manual_time_finish(message: Message, state: FSMContext):
    if not message.text.isdigit(): return
    data = await state.get_data()
    topic = data["topic_name"]
    path = f'settings/{topic}' if message.from_user.id == ADMIN_ID else f'user_settings/{message.from_user.id}/{topic}'
    db.reference(path).set({'time': int(message.text)})
    await state.clear()
    await message.answer("🎊 Tayyor!", reply_markup=get_main_menu())


# --- EXCEL YUKLASH ---
@dp.message(F.text == "📥 Excel yuklash")
async def start_upload(message: Message, state: FSMContext):
    await state.set_state(ExcelUpload.waiting_for_file)
    await message.answer("📂 Excel faylni yuboring:", reply_markup=get_back_kb())


@dp.message(ExcelUpload.waiting_for_file, F.document)
async def get_excel(message: Message, state: FSMContext):
    path = f"temp_{message.from_user.id}.xlsx"
    file = await bot.get_file(message.document.file_id)
    await bot.download_file(file.file_path, path)
    await state.update_data(file_path=path)
    await state.set_state(ExcelUpload.waiting_for_name)
    await message.answer("📝 Mavzu nomi:")


@dp.message(ExcelUpload.waiting_for_name)
async def get_ex_name(message: Message, state: FSMContext):
    await state.update_data(topic_name=message.text.strip().replace(".", "_"))
    await state.set_state(ExcelUpload.waiting_for_time)
    await message.answer("⏱ Vaqt (sekundda):")


@dp.message(ExcelUpload.waiting_for_time)
async def finalize_excel(message: Message, state: FSMContext):
    if not message.text.isdigit(): return
    data = await state.get_data()
    user_id = message.from_user.id
    topic, file_p, t_limit = data['topic_name'], data['file_path'], int(message.text)

    t_path = f'topics/{topic}' if user_id == ADMIN_ID else f'user_topics/{user_id}/{topic}'
    s_path = f'settings/{topic}' if user_id == ADMIN_ID else f'user_settings/{user_id}/{topic}'

    try:
        df = pd.read_excel(file_p, header=None)
        db.reference(s_path).set({'time': t_limit})
        for _, row in df.iterrows():
            if pd.notna(row[0]):
                db.reference(t_path).push({
                    'q': str(row[0]), 'correct': str(row[1]),
                    'wrong': [str(row[2]), str(row[3]), str(row[4])]
                })
        await message.answer("✅ Yuklandi!", reply_markup=get_main_menu())
    except Exception as err:
        await message.answer(f"❌ Xato: {err}")
    finally:
        if os.path.exists(file_p): os.remove(file_p)
        await state.clear()


# --- TEST TANLASH ---
@dp.message(F.text == "📊 Testni boshlash")
async def show_topics(message: Message):
    user_id = message.from_user.id
    g_topics = db.reference('topics').get() or {}
    u_topics = db.reference(f'user_topics/{user_id}').get() or {}

    btns = []
    for name in g_topics.keys():
        row = [InlineKeyboardButton(text=f"🌍 {name}", callback_data=f"q:{name}:global")]
        if user_id == ADMIN_ID: row.append(InlineKeyboardButton(text="🗑", callback_data=f"del:{name}:global"))
        btns.append(row)
    for name in u_topics.keys():
        btns.append([
            InlineKeyboardButton(text=f"🔐 {name} (Shaxsiy)", callback_data=f"q:{name}:private"),
            InlineKeyboardButton(text="🗑", callback_data=f"del:{name}:private")
        ])
    btns.append([InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_main")])
    await message.answer("🎯 Testni tanlang:", reply_markup=InlineKeyboardMarkup(inline_keyboard=btns))


@dp.callback_query(F.data.startswith("del:"))
async def delete_topic(query: CallbackQuery):
    _, name, mode = query.data.split(":")
    if mode == "global" and query.from_user.id != ADMIN_ID: return
    path = f'topics/{name}' if mode == "global" else f'user_topics/{query.from_user.id}/{name}'
    s_path = f'settings/{name}' if mode == "global" else f'user_settings/{query.from_user.id}/{name}'
    db.reference(path).delete()
    db.reference(s_path).delete()
    await query.answer("O'chirildi")
    await show_topics(query.message)


@dp.callback_query(F.data == "back_to_main")
async def back_to_main(query: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if 'timer_task' in data: data['timer_task'].cancel()
    await state.clear()
    await query.message.delete()
    await query.message.answer("Asosiy menyu:", reply_markup=get_main_menu())


@dp.callback_query(F.data.startswith("q:"))
async def init_q(query: CallbackQuery, state: FSMContext):
    _, topic, mode = query.data.split(":")
    path = f'settings/{topic}' if mode == "global" else f'user_settings/{query.from_user.id}/{topic}'
    sets: dict = db.reference(path).get() or {}
    t_limit = sets.get('time', 10)
    await state.update_data(topic=topic, score=0, current_idx=0, time=t_limit, mode=mode, missed_count=0)
    await state.set_state(QuizStates.in_progress)
    await query.message.delete()
    await quiz_engine(query.from_user.id, state)


# --- QUIZ ENGINE ---
async def quiz_engine(user_id, state: FSMContext):
    data = await state.get_data()
    if not data or (await state.get_state()) != QuizStates.in_progress: return

    if data.get('missed_count', 0) >= 3:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Davom etish", callback_data="continue_quiz")],
            [InlineKeyboardButton(text="❌ To'xtatish", callback_data="back_to_main")]
        ])
        await bot.send_message(user_id, "⚠️ 3 ta savolni o'tkazib yubordingiz. Davom etasizmi?", reply_markup=kb)
        await state.set_state(QuizStates.waiting_for_continue)
        return

    path = f"topics/{data['topic']}" if data['mode'] == "global" else f"user_topics/{user_id}/{data['topic']}"
    q_data: dict = db.reference(path).get() or {}
    questions = list(q_data.values())

    idx = data['current_idx']
    if idx >= len(questions):
        user_ref = db.reference(f'users/{user_id}')
        u_info: dict = user_ref.get() or {}
        new_total = u_info.get('total_score', 0) + data['score']
        user_ref.update({'total_score': new_total})
        await bot.send_message(user_id, f"🏁 Yakunlandi!\nNatija: {data['score']}/{len(questions)}\nUmumiy: {new_total}",
                               reply_markup=get_main_menu())
        await state.clear()
        return

    item = questions[idx]
    correct = str(item['correct'])
    options = item.get('wrong', []) + [correct]
    random.shuffle(options)
    correct_id = options.index(correct)

    poll = await bot.send_poll(
        chat_id=user_id, question=f"[{idx + 1}] {item['q']}", options=options,
        type='quiz', correct_option_id=correct_id, is_anonymous=False, open_period=data['time']
    )

    ctrl = await bot.send_message(user_id, "🛑 To'xtatish uchun pastdagi tugmani bosing:",
                                  reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                      [InlineKeyboardButton(text="🛑 To'xtatish", callback_data="back_to_main")]]))

    async def timer():
        await asyncio.sleep(data['time'] + 1)
        st = await state.get_data()
        if st.get('current_idx') == idx:
            await state.update_data(current_idx=idx + 1, missed_count=st.get('missed_count', 0) + 1)
            await quiz_engine(user_id, state)

    task = asyncio.create_task(timer())
    await state.update_data(correct_id=correct_id, timer_task=task, last_msg=ctrl.message_id)


@dp.poll_answer()
async def handle_poll(poll_answer: PollAnswer, state: FSMContext):
    data = await state.get_data()
    if not data or (await state.get_state()) != QuizStates.in_progress: return
    if 'timer_task' in data: data['timer_task'].cancel()

    score = data.get('score', 0)
    if poll_answer.option_ids[0] == data.get('correct_id'): score += 1

    await state.update_data(current_idx=data['current_idx'] + 1, score=score, missed_count=0)
    await quiz_engine(poll_answer.user.id, state)


@dp.callback_query(F.data == "continue_quiz")
async def continue_quiz(query: CallbackQuery, state: FSMContext):
    await query.message.delete()
    await state.update_data(missed_count=0)
    await state.set_state(QuizStates.in_progress)
    await quiz_engine(query.from_user.id, state)


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())