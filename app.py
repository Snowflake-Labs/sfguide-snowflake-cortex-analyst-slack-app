from typing import Any, Dict, List
import os
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
import snowflake.connector
import requests
import pandas as pd
from snowflake.core import Root
from dotenv import load_dotenv
from dotenv import dotenv_values
import matplotlib
import time
import matplotlib.pyplot as plt 
from cortex_chat import CortexChat
from slack_sdk import WebClient  # Voeg deze import toe


matplotlib.use('Agg')
env_vars = dotenv_values(".env")

# Environment Variables
USER = env_vars.get("USER")
ACCOUNT = env_vars.get("ACCOUNT")
PASSWORD = env_vars.get("PASSWORD")
ROLE = env_vars.get("ROLE")
WAREHOUSE = env_vars.get("WAREHOUSE")

ANALYST_ENDPOINT = env_vars.get("ANALYST_ENDPOINT")
RSA_PRIVATE_KEY_PATH = env_vars.get("RSA_PRIVATE_KEY_PATH")

SEMANTIC_MODELS = env_vars.get("SEMANTIC_MODELS")

SLACK_APP_TOKEN = env_vars.get("SLACK_APP_TOKEN")
SLACK_BOT_TOKEN = env_vars.get("SLACK_BOT_TOKEN")

ENABLE_CHARTS = False
DEBUG = True
DASHES = '-'*50
MAX_HISTORY_MESSAGES = 10  # Pas dit aan naar behoefte


# Initialize Slack App
app = App(token=SLACK_BOT_TOKEN)
print(app)

# Initialize Snowflake and CortexChat
conn = snowflake.connector.connect(
    user=USER,
    role=ROLE,
    warehouse=WAREHOUSE,
    authenticator="SNOWFLAKE_JWT",
    private_key_file=RSA_PRIVATE_KEY_PATH,
    account=ACCOUNT
)
cortex_chat = CortexChat(ACCOUNT, USER, RSA_PRIVATE_KEY_PATH, ANALYST_ENDPOINT, SEMANTIC_MODELS)

Root = Root(conn)

@app.message("hello")
def message_hello(message, say):
    say(f"Hey there <@{message['user']}>!")
    print(f"Hey there <@{message['user']}>!")
    say(text="Let's BUILD", blocks=[
        {"type": "header", "text": {"type": "plain_text", "text": ":snowflake: Let's BUILD!"}}
    ])

@app.event("message")
def handle_message_events(ack, body, say):
    ack()
    process_analyst_message(body['event']['text'], say, body)

@app.command("/asksnowflake")
def ask_cortex(ack, body, say):
    ack()
    process_analyst_message(body['text'], say, body)
def get_slack_history(channel_id):
    """Haalt de recente berichten uit een Slack-kanaal op."""
    slack_token = SLACK_BOT_TOKEN  # Gebruik de token van je app
    client = WebClient(token=slack_token)
    try:
        result = client.conversations_history(channel=channel_id, limit=MAX_HISTORY_MESSAGES)
        messages = []
        for message in result["messages"]:
            if "text" in message:  # Zorg ervoor dat het bericht tekst bevat
                messages.append(message["text"])
        return "\n".join(messages)  # Combineer berichten in één string
    except Exception as e:
        print(f"Fout bij het ophalen van channel history: {e}")
        return ""


def process_analyst_message(prompt, say, message):
    channel_id = message['event']['channel']
    print('channel_id:', channel_id)
    slack_history = get_slack_history(channel_id)
    print('slack_history:', slack_history)    
    combined_prompt = f"Gebruik de volgende Slack history als context om de vraag te beantwoorden:\n{slack_history}\n\nVraag: {prompt}"
    prompts = {"original_prompt": prompt, "combined_prompt": combined_prompt}
    print('combine_prompt:', combined_prompt)
    say_question(prompts, say, message)
    response = cortex_chat.query_cortex_analyst(combined_prompt)
    print('response:', response)
    display_analyst_content(response["message"]["content"], say)

    
def say_question(prompts, say, body):
    original_prompt = prompts["original_prompt"]
    combined_prompt = prompts["combined_prompt"] # Voeg dit toe
    say(text=f"Question: {original_prompt}", blocks=[
        {"type": "section", "text": {"type": "plain_text", "text": f":question: Question: {original_prompt}"}},
        {"type": "divider"},
        {"type": "section", "text": {"type": "mrkdwn", "text":f"<@{body['event']['user']}> :robot_face: is doing science. Please wait..."}},
        {"type": "divider"}
    ])

def display_analyst_content(content: List[Dict[str, str]], say):
    for item in content:
        if item["type"] == "text":
             say(item['text'])
        elif item["type"] == "sql":
            say(text="Generated SQL", blocks=[
                {"type": "header", "text": {"type": "plain_text", "text": ":magic_wand: The Query:"}},
                {"type": "rich_text", "elements": [{"type": "rich_text_preformatted", "elements": [{"type": "text", "text": item['statement']}]}]}
            ])
            df = pd.read_sql(item["statement"], conn)
            say(text="Answer:", blocks=[
                {"type": "header", "text": {"type": "plain_text", "text": ":shocked_face_with_exploding_head: The Answer:"}},
                {"type": "rich_text", "elements": [{"type": "rich_text_preformatted", "elements": [{"type": "text", "text": df.to_string()}]}]}
            ])
            if ENABLE_CHARTS and len(df.columns) > 1:
                try:
                    chart_img_url = plot_chart(df)
                    if chart_img_url:
                        say(text="Chart", blocks=[
                            {"type": "image", "title": {"type": "plain_text", "text": "Chart"}, "block_id": "image", "slack_file": {"url": chart_img_url}, "alt_text": "Chart"}
                        ])
                except Exception as e:
                    print(f"Warning: Unable to generate chart - {e}")
        elif item["type"] == "suggestions":
            suggestions = "\n- ".join(item['suggestions'])
            say(text=f"You may try these suggested questions:\n- {suggestions}")

def plot_chart(df):
    plt.figure(figsize=(10, 6))
    plt.pie(df[df.columns[1]], labels=df[df.columns[0]], autopct='%1.1f%%', startangle=90)
    plt.axis('equal')
    file_path = 'chart.jpg'
    plt.savefig(file_path, format='jpg')
    file_upload_url = app.client.files_getUploadURLExternal(filename=file_path, length=os.path.getsize(file_path))
    file_id = file_upload_url['file_id']
    with open(file_path, 'rb') as f:
        requests.post(file_upload_url['upload_url'], files={'file': f})
    response = app.client.files_completeUploadExternal(files=[{"id": file_id, "title": "chart"}])
    time.sleep(2)
    return response['files'][0]['permalink'] if response.get('files') else None

if __name__ == "__main__":
    SocketModeHandler(app, SLACK_APP_TOKEN).start()
