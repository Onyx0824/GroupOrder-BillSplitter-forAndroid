import React, { useState } from 'react';
import { Box, Typography } from '@mui/material';
import { useMutation } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { register } from '../api/client';
import {
  isValidPassword,
  validateRequiredFields,
} from '../utils/validation';

interface SignUpProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const SignUp: React.FC<SignUpProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const signUp = useMutation({
    mutationFn: () => register({ email, password }),
    onSuccess: () => onNavigate('my-group'),
  });

  const isZh = currentLang === 'zh-TW';

  const handleSignUpSubmit = (e: React.FormEvent) => {
    e.preventDefault();
  
    if (!validateRequiredFields(
      [
        { value: email, label: isZh ? '電子郵件' : 'Email' },
        { value: password, label: isZh ? '密碼' : 'Password' },
        { value: confirmPassword, label: isZh ? '確認密碼' : 'Confirm password' },
      ],
      isZh,
    )) {
      return;
    }
  
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      alert(isZh ? '請輸入有效的電子郵件。' : 'Please enter a valid email address.');
      return;
    }
  
    if (!isValidPassword(password)) {
      alert(
        isZh
          ? '密碼至少需要 8 個字元。'
          : 'Password must be at least 8 characters.',
      );
      return;
    }
  
    if (password !== confirmPassword) {
      alert(isZh ? '兩次輸入的密碼不一致。' : 'Passwords do not match.');
      return;
    }
  
    signUp.mutate();
  };

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '註冊' : 'Sign up'}
        </Typography>
      </Box>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        <Box component="form" onSubmit={handleSignUpSubmit} sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
          
          <div className="form-group">
            <label>{isZh ? '電子郵件' : 'Email'}</label>
            <input type="email" className="input-control" placeholder={isZh ? '輸入你的電子郵件...' : 'Enter your email...'} value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>

          <div className="form-group">
            <label>{isZh ? '密碼' : 'Password'}</label>
            <input type="password" className="input-control" placeholder={isZh ? '輸入你的密碼...' : 'Enter your password...'} value={password} onChange={(e) => setPassword(e.target.value)} />
          </div>

          <div className="form-group">
            <label>{isZh ? '確認密碼' : 'Confirm Password'}</label>
            <input type="password" className="input-control" placeholder={isZh ? '確認你的密碼...' : 'Confirm your password...'} value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} />
          </div>

          {signUp.error && (
            <p role="alert" className="forgot-password-status">
              {signUp.error.message}
            </p>
          )}

          <div className="btn-group">
            <button type="button" className="btn-primary" onClick={() => onNavigate('sign-in')}>
              {isZh ? '登入' : 'Sign in'}
            </button>
            <button type="submit" className="btn-primary" disabled={signUp.isPending}>
              {signUp.isPending ? (isZh ? '註冊中…' : 'Signing up…') : (isZh ? '確認' : 'Confirm')}
            </button>
          </div>
        </Box>
      </Box>

      <BottomNav
        currentLang={currentLang}
        currentTheme={currentTheme}
        onToggleLang={onToggleLang}
        onToggleTheme={onToggleTheme}
        onNavigate={onNavigate}
      />
    </Box>
  );
};
