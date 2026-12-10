import { Amplify } from 'aws-amplify'

import {
  signIn,
  signOut,
  signUp,
  confirmSignUp,
  resendSignUpCode,
  getCurrentUser,
  fetchAuthSession
} from 'aws-amplify/auth'

// AWS Cognito 연결 설정
Amplify.configure({
  Auth: {
    Cognito: {
      userPoolId: 'ap-northeast-2_vStEF0NtL',
      userPoolClientId: '617v87mkqneelr9hs34d8oht7e',
      loginWith: {
        email: true
      }
    }
  }
})

// 로그인
export async function login(email, password) {
  return await signIn({
    username: email,
    password: password,
    options: {
      authFlowType: 'USER_PASSWORD_AUTH'
    }
  })
}

// 로그아웃
export async function logout() {
  await signOut()
}

// 현재 로그인 사용자 확인
export async function getUser() {
  try {
    return await getCurrentUser()
  } catch {
    return null
  }
}

// API Gateway 호출에 사용할 JWT
export async function getIdToken() {
  const session = await fetchAuthSession()
  return session.tokens?.idToken?.toString() ?? null
}
// 회원가입: 사용자 풀의 로그인 이름이 이메일이므로 username = email.
// Cognito가 이메일로 6자리 인증 코드를 보낸다.
export async function register(email, password) {
  return await signUp({
    username: email,
    password: password,
    options: {
      userAttributes: { email }
    }
  })
}

// 이메일로 받은 인증 코드 확인
export async function confirmRegistration(email, code) {
  return await confirmSignUp({
    username: email,
    confirmationCode: code
  })
}

// 인증 코드 다시 받기
export async function resendCode(email) {
  return await resendSignUpCode({ username: email })
}
