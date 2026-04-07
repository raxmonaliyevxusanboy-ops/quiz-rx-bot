import logging
import random
import pandas as pd
import os
import asyncio
import json            # <-- Yangi: JSON ma'lumotlar bilan ishlash uchun
import tempfile        # <-- Yangi: Firebase fayli uchun vaqtinchalik joy
import firebase_admin
from firebase_admin import credentials, db

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.types import (Message, ReplyKeyboardMarkup, KeyboardButton,
                           CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile, PollAnswer)

from dotenv import load_dotenv

# .env faylidagi o'zgaruvchilarni yuklaymiz
load_dotenv()
  # --- SOZLAMALAR (XAVFSIZ USUL) ---
TOKEN = os.getenv("BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")
BOT_USERNAME = os.getenv("BOT_USERNAME")
ADMIN_ID = int(os.getenv("ADMIN_ID", 0))

# Firebase ni sozlash (Xavfsiz va toza usul)
# --- FIREBASE NI SOZLASH (Eng xavfsiz va tezkor usul) ---
if not firebase_admin._apps:
    try:
        # 1. Papkadagi fayl nomi aynan shunday ekanligiga ishonch hosil qiling
        # 2. .env ichidagi FIREBASE_CREDENTIALS qatori endi shart emas
        cred = credentials.Certificate("service_account.json")

        firebase_admin.initialize_app(cred, {
            'databaseURL': DATABASE_URL
        })
        print("✅ Firebase muvaffaqiyatli ulandi!")
    except Exception as e:
        print(f"❌ Firebase ulanishda xato yuz berdi: {e}")

    # Bot va Dispatcher (Har doim bloklardan tashqarida tursin)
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


    # --- 🏆 REYTING HANDLERI ---
    @dp.message(F.text == "🏆 Reyting")
    async def show_rating(message: Message, state: FSMContext):
        await state.clear()
        users_ref = db.reference('users').get()
        if not users_ref:
            await message.answer("Hozircha reyting mavjud emas.")
            return
        users_list = []
        for uid, data in users_ref.items():
            users_list.append({
                'name': data.get('name', 'Noma\'lum'),
                'score': data.get('total_score', 0)
            })
        sorted_users = sorted(users_list, key=lambda x: x['score'], reverse=True)[:10]
        text = "🏆 <b>Top 10 foydalanuvchilar:</b>\n\n"
        for i, user in enumerate(sorted_users, 1):
            text += f"{i}. {user['name']} — <b>{user['score']} ball</b>\n"
        await message.answer(text, parse_mode="HTML")


    def get_back_kb():
        return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="⬅️ Ortga")]], resize_keyboard=True)


    def get_cancel_kb():
        return ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="🏁 Testni yakunlash")], [KeyboardButton(text="⬅️ Ortga")]], resize_keyboard=True)


    # --- ASOSIY KOMANDALAR ---
    @dp.message(Command("start"))
    @dp.message(F.text == "⬅️ Ortga")
    async def cmd_start(message: Message, state: FSMContext):
        await state.clear()
        user_id = str(message.from_user.id)

        # --- STATISTIKA QISMI ---
        all_users = db.reference('users').get() or {}
        user_count = len(all_users)

        user_ref = db.reference(f'users/{user_id}').get()

        if not user_ref:
            await state.set_state(UserReg.waiting_for_name)
            await message.answer(
                f"Xush kelibsiz! Botimizda hozirda <b>{user_count}</b> ta foydalanuvchi bor.\n\nBotdan foydalanish uchun ismingizni kiriting:",
                parse_mode="HTML")
            return

        args = message.text.split()
        if len(args) > 1 and args[1].startswith("topic_"):
            topic = args[1].replace("topic_", "")
            sets = db.reference(f'settings/{topic}').get()
            if sets:
                await state.update_data(topic=topic, score=0, current_idx=0, time=sets.get('time', 10), mode="global",
                                        missed_count=0)
                await state.set_state(QuizStates.in_progress)
                await message.answer(f"🚀 {topic} testi boshlanmoqda...")
                await quiz_engine(message.from_user.id, state)
                return

        await message.answer(f"Xush kelibsiz, {user_ref.get('name')}!\nBot foydalanuvchilari soni: <b>{user_count}</b> ta.",
                             reply_markup=get_main_menu(), parse_mode="HTML")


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
        user_data = db.reference(f'users/{user_id}').get()
        if user_data:
            name = user_data.get('name', 'Noma\'lum')
            score = user_data.get('total_score', 0)
            username = f"@{message.from_user.username}" if message.from_user.username else "Mavjud emas"
            text = (
                f"👤 <b>Sizning profilingiz:</b>\n\n"
                f"🆔 <b>ID:</b> <code>{user_id}</code>\n"
                f"📝 <b>Ism:</b> {name}\n"
                f"🌐 <b>Telegram:</b> {username}\n"
                f"🏆 <b>Umumiy ball:</b> {score} ball\n\n"
                f"📈 Testlarda qatnashib ballaringizni oshirib boring!"
            )
            await message.answer(text, parse_mode="HTML", reply_markup=get_main_menu())
        else:
            await state.set_state(UserReg.waiting_for_name)
            await message.answer("Profil topilmadi. Iltimos, ismingizni kiriting:")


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
        await message.answer("❓ Savolni yozing (yoki tugatish uchun '🏁 Testni yakunlash' bosing):",
                             reply_markup=get_cancel_kb())


    @dp.message(ManualCreate.waiting_for_question)
    async def manual_ques(message: Message, state: FSMContext):
        if message.text == "🏁 Testni yakunlash":
            await state.set_state(ManualCreate.waiting_for_time)
            await message.answer("⏱ Har bir savol uchun necha sekund vaqt berilsin?", reply_markup=get_back_kb())
            return
        await state.update_data(current_q=message.text)
        await state.set_state(ManualCreate.waiting_for_correct)
        await message.answer("✅ TO'G'RI javobni yuboring:", reply_markup=get_back_kb())


    @dp.message(ManualCreate.waiting_for_correct)
    async def manual_correct(message: Message, state: FSMContext):
        await state.update_data(correct=message.text)
        await state.set_state(ManualCreate.waiting_for_wrong1)
        await message.answer("❌ 1-NOTO'G'RI javobni yuboring:", reply_markup=get_back_kb())


    @dp.message(ManualCreate.waiting_for_wrong1)
    async def manual_w1(message: Message, state: FSMContext):
        await state.update_data(w1=message.text)
        await state.set_state(ManualCreate.waiting_for_wrong2)
        await message.answer("❌ 2-NOTO'G'RI javobni yuboring:", reply_markup=get_back_kb())


    @dp.message(ManualCreate.waiting_for_wrong2)
    async def manual_w2(message: Message, state: FSMContext):
        await state.update_data(w2=message.text)
        await state.set_state(ManualCreate.waiting_for_wrong3)
        await message.answer("❌ 3-NOTO'G'RI javobni yuboring:", reply_markup=get_back_kb())


    @dp.message(ManualCreate.waiting_for_wrong3)
    async def manual_w3(message: Message, state: FSMContext):
        data = await state.get_data()
        topic = data['topic_name']
        user_id = message.from_user.id
        path = f'topics/{topic}' if user_id == ADMIN_ID else f'user_topics/{user_id}/{topic}'
        db.reference(path).push({
            'q': data['current_q'],
            'correct': data['correct'],
            'wrong': [data['w1'], data['w2'], message.text]
        })
        await state.set_state(ManualCreate.waiting_for_question)
        await message.answer("✨ Savol saqlandi! Keyingi savol yoki '🏁 Testni yakunlash':", reply_markup=get_cancel_kb())


    @dp.message(ManualCreate.waiting_for_time)
    async def manual_time_finish(message: Message, state: FSMContext):
        if not message.text.isdigit(): return
        data = await state.get_data()
        user_id = message.from_user.id
        topic = data["topic_name"]
        path = f'settings/{topic}' if user_id == ADMIN_ID else f'user_settings/{user_id}/{topic}'
        db.reference(path).set({'time': int(message.text)})
        await state.clear()
        await message.answer("🎊 Test to'liq tayyorlandi!", reply_markup=get_main_menu())


    # --- EXCEL YUKLASH (MAXFIYLIK BILAN) ---
    @dp.message(F.text == "📥 Excel yuklash")
    async def start_upload(message: Message, state: FSMContext):
        await state.set_state(ExcelUpload.waiting_for_file)
        await message.answer(
            "📂 Excel yuboring. Ustunlar: A-Savol, B-Tog'ri, C,D,E-Xato.\n⚠️ Siz yuklagan test faqat o'zingizga ko'rinadi.",
            reply_markup=get_back_kb())


    @dp.message(ExcelUpload.waiting_for_file, F.document)
    async def get_excel(message: Message, state: FSMContext):
        path = f"temp_{message.from_user.id}.xlsx"
        file = await bot.get_file(message.document.file_id)
        await bot.download_file(file.file_path, path)
        await state.update_data(file_path=path)
        await state.set_state(ExcelUpload.waiting_for_name)
        await message.answer("📝 Mavzu nomi yozing:", reply_markup=get_back_kb())


    @dp.message(ExcelUpload.waiting_for_name)
    async def get_ex_name(message: Message, state: FSMContext):
        await state.update_data(topic_name=message.text.strip().replace(".", "_"))
        await state.set_state(ExcelUpload.waiting_for_time)
        await message.answer("⏱ Har bir savolga necha sekund?", reply_markup=get_back_kb())


    @dp.message(ExcelUpload.waiting_for_time)
    async def finalize_excel(message: Message, state: FSMContext):
        if not message.text.isdigit(): return
        data = await state.get_data()
        user_id = message.from_user.id
        topic, file_p, t_limit = data['topic_name'], data['file_path'], int(message.text)

        # --- MAXFIYLIK LOGIKASI: Admin bo'lmasa har doim user_topics'ga tushadi ---
        topic_path = f'topics/{topic}' if user_id == ADMIN_ID else f'user_topics/{user_id}/{topic}'
        settings_path = f'settings/{topic}' if user_id == ADMIN_ID else f'user_settings/{user_id}/{topic}'

        try:
            df = pd.read_excel(file_p, header=None)
            db.reference(settings_path).set({'time': t_limit})
            for _, row in df.iterrows():
                if pd.notna(row[0]):
                    db.reference(topic_path).push({
                        'q': str(row[0]), 'correct': str(row[1]),
                        'wrong': [str(row[2]), str(row[3]), str(row[4])]
                    })
            await message.answer("✅ Test yuklandi! U faqat sizning '📊 Testni boshlash' menyuingizda (Shaxsiy) ko'rinadi.",
                                 reply_markup=get_main_menu())
        except Exception as e:
            await message.answer(f"❌ Xato: {e}", reply_markup=get_main_menu())
        finally:
            if os.path.exists(file_p): os.remove(file_p)
            await state.clear()


    # --- TEST TANLASH ---
    @dp.message(F.text == "📊 Testni boshlash")
    async def show_topics(message: Message):
        user_id = message.from_user.id
        global_topics = db.reference('topics').get() or {}
        user_topics = db.reference(f'user_topics/{user_id}').get() or {}
        if not global_topics and not user_topics:
            await message.answer("Hozircha bazada testlar mavjud emas.")
            return
        btns = []
        for name in global_topics.keys():
            row = [InlineKeyboardButton(text=f"🌍 {name}", callback_data=f"q:{name}:global")]
            if user_id == ADMIN_ID:
                row.append(InlineKeyboardButton(text="🗑", callback_data=f"del:{name}:global"))
            btns.append(row)
        for name in user_topics.keys():
            row = [InlineKeyboardButton(text=f"🔐 {name} (Shaxsiy)", callback_data=f"q:{name}:private")]
            row.append(InlineKeyboardButton(text="🗑", callback_data=f"del:{name}:private"))
            btns.append(row)
        btns.append([InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_main")])
        await message.answer("🎯 Testni tanlang:", reply_markup=InlineKeyboardMarkup(inline_keyboard=btns))


    @dp.callback_query(F.data.startswith("del:"))
    async def delete_topic_handler(query: CallbackQuery):
        _, topic_name, mode = query.data.split(":")
        user_id = query.from_user.id
        if mode == "global" and user_id != ADMIN_ID:
            await query.answer("Sizga bu amal taqiqlangan!", show_alert=True)
            return
        path = f'topics/{topic_name}' if mode == "global" else f'user_topics/{user_id}/{topic_name}'
        sets_path = f'settings/{topic_name}' if mode == "global" else f'user_settings/{user_id}/{topic_name}'
        db.reference(path).delete()
        db.reference(sets_path).delete()
        await query.answer(f"✅ {topic_name} o'chirildi!", show_alert=True)
        await show_topics(query.message)
        await query.message.delete()


    @dp.callback_query(F.data == "back_to_main")
    async def back_to_main_callback(query: CallbackQuery, state: FSMContext):
        data = await state.get_data()
        if 'timer_task' in data: data['timer_task'].cancel()

        if await state.get_state() in [QuizStates.in_progress, QuizStates.waiting_for_continue]:
            user_id = query.from_user.id
            score = data.get('score', 0)
            user_ref = db.reference(f'users/{user_id}')
            u_data = user_ref.get()
            new_total = (u_data.get('total_score', 0) if u_data else 0) + score
            user_ref.update({'total_score': new_total})
            await query.message.answer(f"🏁 Test to'xtatildi!\n✅ Natija: {score}\n🏆 Umumiy ball: {new_total}")

        await state.clear()
        await query.message.delete()
        await query.message.answer("Asosiy menyu:", reply_markup=get_main_menu())


    @dp.callback_query(F.data.startswith("q:"))
    async def init_q(query: CallbackQuery, state: FSMContext):
        _, topic, mode = query.data.split(":")
        user_id = query.from_user.id
        path = f'settings/{topic}' if mode == "global" else f'user_settings/{user_id}/{topic}'
        sets = db.reference(path).get()
        t_limit = sets.get('time', 10) if sets else 10
        await state.update_data(topic=topic, score=0, current_idx=0, time=t_limit, mode=mode, missed_count=0)
        await state.set_state(QuizStates.in_progress)
        await query.message.delete()
        await quiz_engine(user_id, state)


    # --- QUIZ ENGINE ---
    async def quiz_engine(user_id, state: FSMContext):
        data = await state.get_data()
        if not data or (await state.get_state()) != QuizStates.in_progress: return

        missed = data.get('missed_count', 0)
        if missed >= 3:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✅ Ha, davom etamiz", callback_data="continue_quiz")],
                [InlineKeyboardButton(text="❌ Yo'q, to'xtatish", callback_data="back_to_main")]
            ])
            await bot.send_message(user_id, "⚠️ Siz 3 ta savolga javob bermadingiz. Testni davom ettirasizmi?",
                                   reply_markup=kb)
            await state.set_state(QuizStates.waiting_for_continue)
            return

        topic, idx, t_limit, mode = data['topic'], data['current_idx'], data['time'], data['mode']
        path = f'topics/{topic}' if mode == "global" else f'user_topics/{user_id}/{topic}'
        questions_data = db.reference(path).get()
        if not questions_data: return
        questions = list(questions_data.values())

        if idx >= len(questions):
            score = data['score']
            user_ref = db.reference(f'users/{user_id}')
            u_data = user_ref.get()
            new_total = (u_data.get('total_score', 0) if u_data else 0) + score
            user_ref.update({'total_score': new_total})
            await bot.send_message(user_id,
                                   f"🏁 Test yakunlandi!\n✅ Bu galgi natija: {score}/{len(questions)}\n🏆 Umumiy ballingiz: {new_total}",
                                   reply_markup=get_main_menu())
            await state.clear()
            return

        item = questions[idx]
        correct_ans = str(item['correct'])
        options = item.get('wrong', []) + [correct_ans]
        random.shuffle(options)
        correct_id = options.index(correct_ans)

        await bot.send_poll(
            chat_id=user_id,
            question=f"[{idx + 1}/{len(questions)}] {item['q']}",
            options=options,
            type='quiz',
            correct_option_id=correct_id,
            is_anonymous=False,
            open_period=t_limit,
            explanation=f"To'g'ri javob: {correct_ans}"
        )

        share_url = f"https://t.me/share/url?url=https://t.me/{BOT_USERNAME}?start=topic_{topic}&text=Bu {topic} testi ekan!"
        share_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Do'stlarga yuborish", url=share_url),
             InlineKeyboardButton(text="🛑 To'xtatish", callback_data="back_to_main")]
        ])
        ctrl_msg = await bot.send_message(user_id, f"⬆️ #{topic} testi ({'Umumiy' if mode == 'global' else 'Shaxsiy'}):",
                                          reply_markup=share_kb)

        async def timer_logic():
            await asyncio.sleep(t_limit + 1)
            curr_state = await state.get_data()
            if curr_state.get('current_idx') == idx:
                try:
                    await bot.delete_message(user_id, ctrl_msg.message_id)
                except:
                    pass
                new_missed = curr_state.get('missed_count', 0) + 1
                await state.update_data(current_idx=idx + 1, missed_count=new_missed)
                await quiz_engine(user_id, state)

        timer_task = asyncio.create_task(timer_logic())
        await state.update_data(correct_id=correct_id, last_ctrl_id=ctrl_msg.message_id, timer_task=timer_task)


    @dp.poll_answer()
    async def handle_poll_answer(poll_answer: PollAnswer, state: FSMContext):
        data = await state.get_data()
        if not data or (await state.get_state()) != QuizStates.in_progress: return
        if 'timer_task' in data: data['timer_task'].cancel()
        score = data.get('score', 0)
        if poll_answer.option_ids[0] == data.get('correct_id'): score += 1
        if 'last_ctrl_id' in data:
            try:
                await bot.delete_message(poll_answer.user.id, data['last_ctrl_id'])
            except:
                pass
        await state.update_data(current_idx=data['current_idx'] + 1, score=score, missed_count=0)
        await asyncio.sleep(0.5)
        await quiz_engine(poll_answer.user.id, state)


    @dp.callback_query(F.data == "continue_quiz")
    async def continue_quiz_handler(query: CallbackQuery, state: FSMContext):
        await query.message.delete()
        await state.update_data(missed_count=0)
        await state.set_state(QuizStates.in_progress)
        await quiz_engine(query.from_user.id, state)


    async def main():
        await dp.start_polling(bot)


    if __name__ == "__main__":
        asyncio.run(main())