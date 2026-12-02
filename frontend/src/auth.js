import { Amplify } from 'aws-amplify'

import {
  signIn,
  signOut,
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