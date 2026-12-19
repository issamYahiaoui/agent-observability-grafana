import React from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';

import { conversationsUrl } from '../constants';

const Conversations = React.lazy(() => import('../pages/Conversations'));
const Conversation = React.lazy(() => import('../pages/Conversation'));

const App = () => (
  <Routes>
    <Route path="conversations" element={<Conversations />} />
    <Route path="conversation" element={<Conversation />} />
    <Route path="*" element={<Navigate to={conversationsUrl()} replace />} />
  </Routes>
);

export default App;
