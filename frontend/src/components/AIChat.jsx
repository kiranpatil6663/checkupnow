import React, { useState, useContext, useRef, useEffect } from 'react';
import axios from 'axios';
import { AppContext } from '../context/AppContext';
import { toast } from 'react-toastify';

const AIChat = () => {
  const { token } = useContext(AppContext);
  const aiServiceUrl = import.meta.env.VITE_AI_SERVICE_URL;

  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState([
    { role: 'assistant', text: "Hi! I can help you find a doctor, check availability, or manage your appointments. What do you need?" }
  ]);
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const messagesEndRef = useRef(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isOpen]);

  const sendMessage = async () => {
    const trimmed = input.trim();
    if (!trimmed) return;

    const updatedMessages = [...messages, { role: 'user', text: trimmed }];
    setMessages(updatedMessages);
    setInput('');
    setIsLoading(true);

    const recentHistory = updatedMessages
      .slice(0, -1)
      .slice(-6)
      .map((m) => ({ role: m.role, text: m.text }));

    try {
      const { data } = await axios.post(`${aiServiceUrl}/api/ai/chat`, {
        message: trimmed,
        token: token || null,
        history: recentHistory,
      });

      if (data.success) {
        setMessages((prev) => [...prev, { role: 'assistant', text: data.reply }]);
      } else {
        setMessages((prev) => [...prev, { role: 'assistant', text: "Sorry, I couldn't process that." }]);
      }
    } catch (error) {
      console.log(error);
      const errorDetail = error?.response?.data?.detail;
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', text: errorDetail || "I'm having trouble connecting right now. Please try again shortly." },
      ]);
    } finally {
      setIsLoading(false);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  return (
    <>
      <button
        onClick={() => setIsOpen((prev) => !prev)}
        className="fixed bottom-6 right-6 bg-primary text-white rounded-full w-14 h-14 flex items-center justify-center shadow-lg hover:scale-105 transition-all z-50"
        aria-label="Open AI Assistant"
      >
        {isOpen ? '✕' : '💬'}
      </button>

      {isOpen && (
        <div className="fixed bottom-24 right-6 w-80 sm:w-96 h-[28rem] bg-white border border-gray-200 rounded-xl shadow-xl flex flex-col z-50">
          <div className="bg-primary text-white px-4 py-3 rounded-t-xl">
            <p className="font-medium">CheckUpNow Assistant</p>
            {!token && (
              <p className="text-xs text-white/80 mt-0.5">Log in to book, cancel, or reschedule through chat</p>
            )}
          </div>

          <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3 text-sm">
            {messages.map((msg, index) => (
              <div key={index} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                <div
                  className={`max-w-[85%] px-3 py-2 rounded-lg ${
                    msg.role === 'user'
                      ? 'bg-primary text-white rounded-br-none'
                      : 'bg-gray-100 text-gray-700 rounded-bl-none'
                  }`}
                >
                  {msg.text.split('\n').map((line, i) => (
                    <p key={i} className={line.trim() === '' ? 'h-2' : 'leading-relaxed'}>
                      {line}
                    </p>
                  ))}
                </div>
              </div>
            ))}
            {isLoading && (
              <div className="flex justify-start">
                <div className="bg-gray-100 text-gray-400 px-3 py-2 rounded-lg rounded-bl-none text-xs">
                  Typing...
                </div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>

          <div className="border-t border-gray-200 p-3 flex gap-2">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Ask about doctors or appointments..."
              className="flex-1 border border-gray-300 rounded-full px-3 py-2 text-sm focus:outline-none focus:border-primary"
              disabled={isLoading}
              maxLength={1000}
            />
            <button
              onClick={sendMessage}
              disabled={isLoading || !input.trim()}
              className="bg-primary text-white rounded-full px-4 py-2 text-sm disabled:opacity-50"
            >
              Send
            </button>
          </div>
        </div>
      )}
    </>
  );
};

export default AIChat;