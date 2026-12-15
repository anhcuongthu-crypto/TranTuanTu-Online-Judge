import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'vn.trantu.oj',
  appName: 'TranTu OJ',
  webDir: 'www',
  server: {
    allowNavigation: [
      'trantuantu-online-judge.onrender.com'
    ]
  },
  ios: {
    contentInset: 'automatic',
    backgroundColor: '#F5F7FB'
  }
};

export default config;
